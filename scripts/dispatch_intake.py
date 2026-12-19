"""Explicit host-only evidence + planning dispatch; never called by the HTTP runtime."""

import argparse
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from menumotion_api.change_requests import pending_batches, prepare_batch
from menumotion_api.evidence.instructions import draft_instructions
from menumotion_api.evidence.loopback import create_local_preview
from menumotion_api.evidence.reading import read_paper
from menumotion_api.evidence.rules import BRIEF_RULES
from menumotion_api.intake_data import read_data
from menumotion_api.intake_dispatch import NO_ROUTE, dispatch_project, planning_progress
from menumotion_api.llm.runtime import RuntimeConfig
from menumotion_api.llm.types import Stage, content_hash
from menumotion_api.planner.service import plan_project
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectStore

from scripts.build_local_evidence import local_store


def report(message: str) -> None:
    print(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {message}", flush=True)


# One file routes every stage; change its "use" line to switch the LLM (2026-11-19).
DEFAULT_ROUTING = Path(__file__).resolve().parents[1] / "infra/llm/routing.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=UUID)
    parser.add_argument(
        "--watch", action="store_true", help="Automatically consume new frozen intakes"
    )
    parser.add_argument(
        "--llm-config",
        type=Path,
        default=DEFAULT_ROUTING,
        help=f"Host-owned JSON stage routing config (default: {DEFAULT_ROUTING}; "
        'its "use" line picks the LLM for every stage)',
    )
    args = parser.parse_args()
    if not args.project and not args.watch:
        parser.error("Choose --project or --watch")
    report("Starting intake dispatcher" + (" in watch mode." if args.watch else "."))
    store = local_store()
    configured = RuntimeConfig.load(args.llm_config).build_gateway(
        store,
        required_stages=(
            Stage.DATA,
            Stage.EVIDENCE,
            Stage.INSTRUCTIONS,
            Stage.FIGURE_ANALYSIS,
            Stage.KEY_CLAIMS,
            Stage.PLAN,
            Stage.LAB,
            Stage.PAGE,
            Stage.REVISION,
        ),
    )
    report(f"Loaded routing config: {args.llm_config}")
    for stage, config in configured.config.routes.items():
        route = config.primary
        report(
            f"Route {stage.value}: {route.provider} / {route.model}; "
            f"deadline {config.timeout_seconds}s, "
            f"up to {config.attempt_timeout_seconds or config.timeout_seconds}s per attempt, "
            f"up to {config.max_attempts} attempts"
        )
    report("Checking the local database for queued projects and revisions.")

    def progress(project: UUID, message: str) -> None:
        planning_progress(store, project, message)
        report(f"Project {project}: {message}.")

    name = configured.config.routes[Stage.EVIDENCE].primary.model

    def paper_reader(store: ProjectStore, project: UUID, owner: UUID) -> None:
        report(f"Project {project}: reading the paper before Check.")

        def page_done(entry: dict[str, Any]) -> None:
            report(f"Project {project}: read part {entry['completed']} of {entry['total']}.")

        # Drafting inputs: the saved preferences and the figure choices. A change to
        # either (after "Edit preferences") redrafts the prompts (owner, 2026-11-20).
        with store.connection() as raw_conn:
            conn: Any = raw_conn
            row = conn.execute(
                "SELECT u.preferences,i.report,i.corrections FROM uploads u "
                "JOIN intake_sessions i ON i.upload_id=u.id AND i.project_id=u.project_id "
                "WHERE i.project_id=%s",
                (project,),
            ).fetchone()
        raw_preferences = row["preferences"] if row else None
        preferences = raw_preferences if isinstance(raw_preferences, dict) else None
        choices = (row.get("corrections") or {}).get("figures", {}) if row else {}
        figure_preferences = [
            {**figure, "treatment": choices.get(figure["id"], figure.get("treatment", "original"))}
            for figure in ((row.get("report") or {}).get("figures", []) if row else [])
        ]
        draft_key = content_hash(
            {
                "preferences": {
                    k: v
                    for k, v in (preferences or {}).items()
                    if k != "awaiting_video_preferences"
                },
                "figures": {f["id"]: f["treatment"] for f in figure_preferences if "id" in f},
            }
        )

        def drafter(brief: dict[str, Any], captions: list[str]) -> dict[str, str] | None:
            report(f"Project {project}: drafting video and lab instructions.")
            return draft_instructions(
                store,
                project,
                owner,
                brief,
                captions,
                configured,
                preferences=preferences,
                figure_preferences=figure_preferences,
            )

        read_paper(
            store,
            project,
            owner,
            name,
            gateway=configured,
            progress=page_done,
            drafter=drafter,
            draft_key=draft_key,
        )
        report(f"Project {project}: paper reading pass finished.")

    def evidence(
        project: UUID, intake: UUID, owner: UUID, store: ProjectStore, key: str
    ) -> dict[str, Any]:
        report(f"Project {project}: evidence extraction started.")

        def evidence_progress(entry: dict[str, Any]) -> None:
            # "N of M" lets the storyboard page draw a determinate progress bar.
            progress(project, f"Reviewed evidence batch {entry['completed']} of {entry['total']}")
            report(
                f"Project {project}: evidence page {entry['page']}, "
                f"batch {entry['batch']} finished ({entry['seconds']:.1f}s)."
            )

        result = create_local_preview(
            project,
            intake,
            owner,
            store,
            name,
            [],
            gateway=configured,
            progress=evidence_progress,
            retry_count=int(match.group(1)) if (match := re.search(r"-retry-([1-3])$", key)) else 0,
        )
        report(f"Project {project}: evidence extraction finished.")
        return result

    def planner(
        project: UUID, owner: UUID, pack: UUID, store: ProjectStore, key: str
    ) -> dict[str, Any]:
        report(f"Project {project}: planning started for the selected outputs.")
        result = plan_project(
            project,
            owner,
            pack,
            store,
            configured,
            key,
            context_bytes=100_000,
            progress=lambda message: progress(project, message),
        )
        report(f"Project {project}: planning finished.")
        return result

    def reader(store: ProjectStore, project: UUID, owner: UUID, items: list[Any]) -> dict[str, Any]:
        report(f"Project {project}: table reading started.")
        result = read_data(store, project, owner, items, configured)
        report(f"Project {project}: table reading finished.")
        return result

    failed_batches: set[UUID] = set()
    next_idle_report = 0.0
    while True:
        if args.project:
            identities = [args.project]
        else:
            try:
                rows = waiting_projects(store)
            except Exception as error:  # database restarting: wait and retry
                if not args.watch:
                    raise
                report(f"Queue unavailable: {error!r}")
                time.sleep(5)
                continue
            identities = [UUID(str(row["project_id"])) for row in rows]
        for identity in identities:
            report(f"Project {identity}: dispatch started.")
            try:
                dispatch_project(
                    store,
                    identity,
                    LOCAL_USER_ID,
                    evidence=evidence,
                    planner=planner,
                    reader=reader,
                    paper_reader=paper_reader,
                    evidence_mode="local_semantic_preview",
                )
                report(f"Project {identity}: dispatch pass finished.")
            except Exception as error:
                # One project's failure (or a database restart) must not stop the
                # watcher for every other project; log it and keep going.
                if not args.watch:
                    raise
                report(f"Project {identity} not dispatched: {error!r}")
        # Submit changes: prepare waiting batches through the same local agent route.
        revisions_started = 0
        for project, batch_id in pending_batches(store, LOCAL_USER_ID):
            if batch_id in failed_batches:
                continue
            revisions_started += 1
            report(f"Project {project}: revision batch {batch_id} started.")
            try:
                configured.recover_expired(project, LOCAL_USER_ID)

                def step(item: str | None, message: str, project: UUID = project) -> None:
                    report(f"Project {project}: {item or 'batch'}: {message}.")

                prepare_batch(project, LOCAL_USER_ID, batch_id, store, configured, report=step)
                report(f"Project {project}: revision batch {batch_id} finished.")
            except Exception as error:  # keep watching; never retry it in a hot loop
                failed_batches.add(batch_id)
                report(f"Change batch {batch_id} not prepared: {error}")
        if not args.watch:
            return
        now = time.monotonic()
        if identities or revisions_started:
            next_idle_report = 0.0
        elif now >= next_idle_report:
            report(
                "Idle: no eligible projects or revisions queued. "
                "Failed projects remain paused; use --project <UUID> "
                "to retry after fixing the error. "
                "Polling every 2s; idle status repeats every 30s."
            )
            next_idle_report = now + 30
        time.sleep(2)


def waiting_projects(store: ProjectStore) -> list[Any]:
    """Projects with planning, data reading or paper reading waiting for the host route."""
    with store.connection() as conn:
        return list(
            conn.execute(
                "SELECT work.project_id FROM (SELECT r.project_id FROM planning_requests r "
                "JOIN projects p ON p.id=r.project_id WHERE p.owner_id=%s "
                "AND (p.is_fixture OR p.is_published) AND p.status='planning' AND "
                "(r.status IN ('queued','running') OR "
                "(r.status='not_started' AND r.message=%s)) "
                # Real uploads waiting for their tables to be read (plan 3.13).
                "UNION SELECT i.project_id FROM intake_sessions i "
                "JOIN projects p ON p.id=i.project_id WHERE p.owner_id=%s "
                "AND p.is_published AND i.status='needs_input' AND i.data_decisions IS NULL "
                "AND NOT EXISTS (SELECT 1 FROM uploads u WHERE u.id=i.upload_id "
                "AND u.preferences->>'awaiting_video_preferences'='true') "
                # Parsed manuscripts not yet read by the AI (early reading, 2026-11-16).
                "UNION SELECT i.project_id FROM intake_sessions i "
                "JOIN projects p ON p.id=i.project_id WHERE p.owner_id=%s "
                "AND (p.is_fixture OR p.is_published) AND i.status='needs_input' "
                "AND i.snapshot_id IS NOT NULL AND EXISTS "
                "(SELECT 1 FROM uploads u WHERE u.id=i.upload_id "
                "AND coalesce(u.preferences->>'awaiting_video_preferences','false')='false') "
                "AND EXISTS "
                "(SELECT 1 FROM jsonb_array_elements(i.report->'files') f "
                "WHERE f->>'kind'='pdf' AND coalesce(f->>'role',"
                "i.role_suggestions->(f->>'source_id')->>'role')='manuscript') AND NOT EXISTS "
                "(SELECT 1 FROM paper_readings r WHERE r.project_id=i.project_id "
                "AND r.snapshot_id=i.snapshot_id AND r.brief_rules=%s) "
                ") work WHERE NOT coalesce((SELECT (e.payload->>'cancelled')::boolean "
                "FROM project_events e WHERE e.project_id=work.project_id "
                "AND e.event_type='operation.control' ORDER BY e.sequence DESC LIMIT 1),false) "
                "LIMIT 10",
                (LOCAL_USER_ID, NO_ROUTE, LOCAL_USER_ID, LOCAL_USER_ID, BRIEF_RULES),
            ).fetchall()
        )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        report("Intake dispatcher stopped.")
