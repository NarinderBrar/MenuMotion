"""Fixture CPU approval, immutable snapshots, queue graph and private candidates."""

import logging
from math import ceil
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Response
from menumotion_agent.adapters.sandbox import get_adapter
from menumotion_agent.adapters.sdk import Chunk
from menumotion_agent.composition import Segment, timing
from menumotion_agent.composition import runtime_version as composition_runtime
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb
from pydantic import Field

from menumotion_api.compose import (
    ComposeRequest,
    build_composition,
    enqueue_composition,
    get_composition,
)
from menumotion_api.jobs import QueueDep
from menumotion_api.motion_plans import approved_motion_plans
from menumotion_api.operation_control import check_operation, control
from menumotion_api.planner.contracts import MAX_VIDEO_SECONDS, MIN_VIDEO_SECONDS
from menumotion_api.planner.service import read_plan
from menumotion_api.previews import bind_visual_inputs, still_chunk
from menumotion_api.production_narration import narration_artifact, recording_choice
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    ProjectNotFound,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)
from menumotion_api.render_jobs import enqueue_render, render_identity
from menumotion_api.revision_rules import checked_document
from menumotion_api.revisions import (
    Preconditions,
    append_revision,
    draft,
    precondition,
    projected,
    revision,
    save_draft,
)
from menumotion_specs.canonical import content_hash
from menumotion_specs.models import ProjectSpec, Timing

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Private production"])


class Approval(Preconditions):
    presentation: Literal["detailed", "schematic"] = "detailed"
    # Local testing renders at 640x360 (preview tier) unless final is asked for; the
    # 1080p default returns for release (owner, 2026-11-18).
    quality: Literal["preview", "final"] = "preview"
    scene_ids: list[str] = Field(default_factory=list, max_length=30)
    dirty_unsaved: bool = Field(default=False, strict=True)
    voiceover_artifact_id: UUID | None = None
    segments: list[Segment] = Field(default_factory=list, max_length=1000)
    narration_mode: Literal["ai", "uploaded", "silent"] | None = None


def select_scenes(document: ProjectSpec, ids: list[str]) -> ProjectSpec:
    selected = set(ids) if ids else {s.id for s in document.storyboard.scenes}
    if len(ids) != len(set(ids)) or selected - {s.id for s in document.storyboard.scenes}:
        raise JobConflict("Unknown or repeated scene selection")
    return document.model_copy(
        update={
            "storyboard": document.storyboard.model_copy(
                update={"scenes": [s for s in document.storyboard.scenes if s.id in selected]}
            )
        }
    )


def approval_warnings(project: Any, current: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    warnings = []
    if not local_input_allowed(project):
        warnings.append("Only supported synthetic or published-paper inputs can be approved")
    if project.status == "final_review":
        warnings.append("Rendering is complete. Open final review to approve the finished video")
    elif project.status == "generating":
        warnings.append("The storyboard is already approved and rendering is in progress")
    elif project.status != "storyboard_review":
        warnings.append(
            f"Storyboard approval requires storyboard review; current state: {project.status}"
        )
    if current["stale"]:
        warnings.append("Draft is stale; reload and reconcile")
    # Project-level plan findings (such as numeric conflicts) stay blocking. Item-level
    # findings live in each scene's or chapter's `unresolved` list and are judged on the
    # current draft (`draft_item_issues`), so an author's fix is not ignored.
    from menumotion_api.figure_workflow import FIGURE_CHOICE_ISSUES, workflow_issues

    document = current.get("document") or {}
    workflow = (document.get("storyboard") or {}).get("figure_workflow")
    scene_ids = {s.get("id") for s in (document.get("storyboard") or {}).get("scenes", [])}
    messages = (
        plan_issue_message(i, plan, scene_ids)
        for i in plan.get("project_issues", [])
        if i["severity"] in ("critical", "error")
        and not (workflow and i.get("code") in FIGURE_CHOICE_ISSUES)
    )
    blocking_plan = [m for m in messages if m is not None]
    if blocking_plan:
        warnings.append("Resolve blocking plan issues before approval: " + " ".join(blocking_plan))
    from menumotion_api.scene_outcome import scene_outcome

    not_generated = [
        scene["id"]
        for scene in (document.get("storyboard") or {}).get("scenes", [])
        if scene_outcome(
            scene, detailed=(document.get("storyboard") or {}).get("production_style") == "detailed"
        )["render_blocked"]
    ]
    if not_generated:
        warnings.append(
            "Generate these scenes first (not generated yet): " + ", ".join(not_generated)
        )
    blocking_items = draft_item_issues(current)
    if blocking_items:
        warnings.append("Resolve blocking issues on " + ", ".join(blocking_items))
    if workflow:
        warnings.extend(workflow_issues(current["document"]))
    return warnings


def plan_issue_message(
    issue: dict[str, Any], plan: dict[str, Any], scene_ids: set[Any]
) -> str | None:
    """The author-facing text of a blocking project-level plan finding, or ``None``
    once the current draft has resolved it. Only an author-omission violation can be
    re-judged on the draft: it clears when every scene the planner said covers the
    omitted topic has been removed."""
    message = str(issue.get("message") or "A project-level plan check failed.")
    if issue.get("code") != "coverage_author_omission_violated":
        return message
    element = str(issue.get("field_path") or "").removeprefix("coverage/")
    for source in ("validated_plan", "proposal"):
        for claim in (plan.get(source) or {}).get("coverage") or []:
            if claim.get("element") == element:
                remaining = [s for s in claim.get("scene_ids") or [] if s in scene_ids]
                if not remaining:
                    return None
                return f"{message} Remove scene {', '.join(remaining)} to leave it out."
    return message


def draft_item_issues(current: dict[str, Any]) -> list[str]:
    """Scenes and lab chapters that still fail the planner checks on the draft as it is
    now. The ``unresolved`` lists saved at planning time go stale: an author's edit or an
    accepted change request does not clear them, and some (motion-sketch bindings) point
    at plan parts the draft does not even hold. They are used only if the draft cannot
    be re-checked."""
    document = current.get("document") or {}
    try:
        fresh = current_item_issues(document)
    except Exception:
        fresh = None
    found = []
    for index, scene in enumerate((document.get("storyboard") or {}).get("scenes", [])):
        issues = (
            fresh.get(f"scenes/{index}", []) if fresh is not None else scene.get("unresolved", [])
        )
        from menumotion_api.production_mode import VISUAL_ADVISORIES

        if any(
            i.get("severity") in ("critical", "error")
            and not (scene.get("visual") and i.get("code") in VISUAL_ADVISORIES)
            for i in issues
        ):
            found.append(f"scene {scene['id']}")
    for index, chapter in enumerate((document.get("lab") or {}).get("chapters", [])):
        issues = (
            fresh.get(f"lab/chapters/{index}", [])
            if fresh is not None
            else chapter.get("unresolved", [])
        )
        if any(i.get("severity") in ("critical", "error") for i in issues):
            found.append(f"chapter {chapter['id']}")
    return found


def current_item_issues(document: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Planner findings on the current draft, grouped by ``scenes/<i>`` and
    ``lab/chapters/<i>``; the same check an accepted change request must pass."""
    from menumotion_api.change_rules import plan_projection
    from menumotion_api.planner.catalog import stub_catalog
    from menumotion_api.planner.contracts import InstructionReport
    from menumotion_api.planner.rules import validate_plan
    from menumotion_specs.models import EvidencePack

    proposal = plan_projection(document)
    result = validate_plan(
        proposal,
        pack=EvidencePack.model_validate(document["evidence"]),
        catalog=stub_catalog(),
        instructions=InstructionReport(
            figure_treatments=((document.get("storyboard") or {}).get("figure_workflow") or {}).get(
                "choices", {}
            ),
            target_seconds=max(
                MIN_VIDEO_SECONDS,
                min(MAX_VIDEO_SECONDS, sum(s.duration_s for s in proposal.scenes)),
            ),
        ),
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for issue in result.issues:
        parts = (issue.field_path or "").split("/")
        if parts[0] == "scenes" and len(parts) > 1:
            key = "/".join(parts[:2])
        elif parts[:2] == ["lab", "chapters"] and len(parts) > 2:
            key = "/".join(parts[:3])
        else:
            continue
        from menumotion_api.production_mode import VISUAL_ADVISORIES

        if issue.code in VISUAL_ADVISORIES and parts[0] == "scenes" and len(parts) > 1:
            if document["storyboard"]["scenes"][int(parts[1])].get("visual"):
                issue = issue.model_copy(update={"severity": "warning"})
        grouped.setdefault(key, []).append(issue.model_dump(mode="json"))
    return grouped


def graph_estimate(
    conn: Any,
    store: ProjectStore,
    pid: UUID,
    doc: ProjectSpec,
    segments: list[Segment] | None = None,
    *,
    presentation: Literal["detailed", "schematic"] = "detailed",
    quality: Literal["preview", "final"] = "preview",
) -> dict[str, Any]:
    from menumotion_api.scene_outcome import require_scene_visuals
    from menumotion_api.video_duration import require_duration

    require_scene_visuals(
        [s.model_dump(mode="json") for s in doc.storyboard.scenes],
        detailed=doc.storyboard.production_style == "detailed",
    )
    duration_check = require_duration(conn, pid, doc, segments or [])
    graph: dict[str, Any] = {}
    seconds, cost = 0.0, 0
    total_duration = 0.0
    fps = 30  # Full animation at every render quality (owner, 2026-11-20).
    resolution = [640, 360] if quality == "preview" else [1920, 1080]
    motions = approved_motion_plans(conn, pid, doc) if presentation == "schematic" else {}
    for scene in doc.storyboard.scenes:
        if scene.id in motions and (scene.visual is None or scene.visual.adapter != "matplotlib"):
            duration, _, _ = timing(scene, segments or [])
            total_duration += duration
            graph[scene.id] = {
                "renderer": "motion_sketch",
                "presentation": "schematic",
                "quality": quality,
                "chunks": [],
                "keys": [],
                "content_hash": scene.content_hash,
                "cached": 0,
                "evidence_label": "illustration",
                "motion": motions[scene.id],
            }
            seconds += duration * 3
            continue
        try:
            duration, _, _ = timing(scene, segments or [])
            total_duration += duration
            if scene.visual and scene.visual.template == "concept_sketch@1":
                raise ValueError(
                    f"{scene.title}: concept sketches are preview-only; "
                    "select a production renderer"
                )
            still, _ = still_chunk(
                conn, pid, bind_visual_inputs(conn, store, pid, scene, doc), production=True
            )
        except ValueError as error:
            raise JobConflict(str(error).splitlines()[0]) from error
        spec = still.spec.model_copy(
            update={
                "quality": quality,
                "timing": Timing(
                    fps=30 if still.spec.adapter == "compositor" else fps,
                    frames=60
                    if still.spec.adapter == "compositor"
                    else max(1, round(duration * fps)),
                ),
                "resolution": [512, 288] if still.spec.adapter == "compositor" else resolution,
            }
        )
        adapter = get_adapter(spec.adapter)
        if adapter.validate(spec):
            raise JobConflict("Unsupported production render")
        estimate = adapter.estimate(spec)
        if estimate.pool != "cpu" or estimate.cost_usd:
            raise JobConflict("Only unpriced local CPU production is enabled")
        chunks = adapter.plan(spec)
        missing = []
        for chunk in chunks:
            key = render_identity(chunk, scene.content_hash)
            cached = conn.execute(
                "SELECT 1 FROM render_cache WHERE project_id=%s AND cache_key=%s", (pid, key)
            ).fetchone()
            missing.append(not bool(cached))
        seconds += estimate.seconds * sum(missing) / len(chunks)
        cost += ceil(estimate.cost_usd * 1_000_000 * sum(missing) / len(chunks))
        graph[scene.id] = {
            "renderer": spec.adapter,
            "template": spec.template,
            "adapter_version": spec.adapter_version,
            "presentation": presentation,
            "quality": quality,
            "chunks": [c.model_dump(mode="json") for c in chunks],
            "keys": [render_identity(c, scene.content_hash) for c in chunks],
            "content_hash": scene.content_hash,
            "cached": missing.count(False),
            "evidence_label": "illustration"
            if spec.template == "concept_sketch@1"
            else scene.evidence_label,
        }
    return {
        "quality": quality,
        "duration_s": total_duration,
        "video_duration": {
            key: duration_check[key]
            for key in ("target_seconds", "resolution_id", "composition_seconds")
        },
        "graph": graph,
        "render_seconds": seconds,
        "priced_microusd": cost,
        "composition": "Local CPU, unpriced; encode time excluded",
        "pool": "cpu",
    }


def prepare(
    conn: Any, store: ProjectStore, pid: UUID, owner: UUID, body: Approval
) -> tuple[Any, Any, Any]:
    project = store.lock_project(conn, pid, owner)
    head = revision(conn, pid)
    current = draft(conn, pid, head)
    precondition(conn, pid, body, current)
    plan = read_plan(conn, pid)["document"]
    warnings = approval_warnings(project, current, plan)
    if body.dirty_unsaved:
        warnings.append("Save local edits before approval")
    if warnings:
        raise JobConflict("; ".join(warnings))
    if project.job_revision != head["revision"]:
        raise JobConflict("Revision fence differs")
    document = checked_document(current["document"])
    issues = [i for scene in document.storyboard.scenes for i in scene.unresolved]
    if document.lab:
        issues += [i for chapter in document.lab.chapters for i in chapter.unresolved]
    from menumotion_api.figure_workflow import FIGURE_CHOICE_ISSUES

    if any(
        i.severity in ("critical", "error")
        and not (document.storyboard.figure_workflow and i.code in FIGURE_CHOICE_ISSUES)
        for i in issues
    ):
        raise JobConflict("Resolve blocking draft issues before approval")
    return head, current, select_scenes(checked_document(current["document"]), body.scene_ids)


@router.post("/v1/projects/{project_id}/production-estimate")
def estimate_production(
    project_id: UUID, body: Approval, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        head, current, doc = prepare(conn, store, project_id, profile.user_id, body)
        artifact = narration_artifact(
            conn,
            project_id,
            body.narration_mode,
            body.voiceover_artifact_id,
            current.get("document", head["document"]),
        )
        narration = recording_choice(conn, project_id, artifact, body.segments)
        result = graph_estimate(
            conn,
            store,
            project_id,
            doc,
            [Segment.model_validate(s) for s in narration["segments"]],
            presentation=body.presentation,
            quality=body.quality,
        )
        return {k: v for k, v in result.items() if k != "graph"} | {"allowed": True}


@router.post("/v1/projects/{project_id}/approve")
def approve(
    project_id: UUID,
    body: Approval,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    queue: QueueDep,
) -> dict[str, Any]:
    with store.connection() as conn:
        head, current, doc = prepare(conn, store, project_id, profile.user_id, body)
        check_operation(conn, project_id)
        narration = recording_choice(
            conn,
            project_id,
            narration_artifact(
                conn,
                project_id,
                body.narration_mode,
                body.voiceover_artifact_id,
                current.get("document", head["document"]),
            ),
            body.segments,
            bind=True,
        )
        estimate = graph_estimate(
            conn,
            store,
            project_id,
            doc,
            [Segment.model_validate(s) for s in narration["segments"]],
            presentation=body.presentation,
            quality=body.quality,
        )
        # No project spending limit (owner, 2026-11-12, plan 5.6.5): costs are recorded
        # in the ledger and shown as billed so far, never refused.
        # Same freeze primitive as revisions.py, in the reservation/queue transaction.
        if current["dirty"]:
            head = append_revision(conn, project_id, current["document"], head)
            save_draft(conn, project_id, current["version"] + 1, head["revision"], projected(head))
        doc = select_scenes(checked_document(head["document"]), body.scene_ids)
        run_id = uuid4()
        conn.execute(
            "INSERT INTO generation_runs(id,project_id,revision,status) "
            "VALUES (%s,%s,%s,'running')",
            (run_id, project_id, head["revision"]),
        )
        conn.execute(
            "INSERT INTO production_snapshots(project_id,run_id,document,selection,graph,estimate,"
            "reserved_microusd,narration) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                project_id,
                run_id,
                Jsonb(head["document"]),
                Jsonb([s.id for s in doc.storyboard.scenes]),
                Jsonb(estimate["graph"]),
                Jsonb(estimate),
                estimate["priced_microusd"],
                Jsonb(narration),
            ),
        )
        conn.execute("UPDATE projects SET status='generating' WHERE id=%s", (project_id,))
        queue_render_window(conn, queue, project_id, estimate["graph"], revision=head["revision"])
        advance_production(conn, queue, project_id)
        return {"run_id": str(run_id), "revision": head["revision"], "estimate": estimate}


def manifest(
    snapshot: dict[str, Any], scenes: list[dict[str, Any]], outputs: dict[str, Any]
) -> dict[str, Any]:
    return {
        "schema": "menumotion-private-candidate-v1",
        "approved_revision": snapshot["document"]["revision"],
        "approved_revision_hash": snapshot["document"]["content_hash"],
        "render_quality": snapshot.get("estimate", {}).get("quality", "final"),
        "video_duration": snapshot.get("estimate", {}).get("video_duration"),
        "scenes": scenes,
        "composition": outputs,
    }


RENDER_WINDOW = 8


def queue_render_window(
    conn: Any, queue: Queue, pid: UUID, graph: dict[str, Any], *, revision: int
) -> None:
    """Enqueue a bounded window so full-duration jobs do not expire waiting in line.

    The caller holds the project lock. Completed chunks refill the same immutable
    graph; failed chunks remain available for the existing explicit retry action.
    """
    keys = [key for node in graph.values() for key in node["keys"]]
    if not keys:
        return
    rows = conn.execute(
        "SELECT DISTINCT ON (spec->>'cache_key') spec->>'cache_key' AS key,status "
        "FROM jobs WHERE project_id=%s AND target_revision=%s AND spec->>'cache_key'=ANY(%s) "
        "ORDER BY spec->>'cache_key',created_at DESC,(status='cancelled'),id DESC",
        (pid, revision, keys),
    ).fetchall()
    statuses = {row["key"]: row["status"] for row in rows}
    cached = {
        row["cache_key"]
        for row in conn.execute(
            "SELECT cache_key FROM render_cache WHERE project_id=%s AND cache_key=ANY(%s)",
            (pid, keys),
        ).fetchall()
    }
    active = sum(status in {"queued", "leased"} for status in statuses.values())
    for node in graph.values():
        for key, raw in zip(node["keys"], node["chunks"], strict=True):
            if active >= RENDER_WINDOW:
                return
            if key in cached or (key in statuses and statuses[key] != "cancelled"):
                continue
            enqueue_render(
                conn,
                queue,
                pid,
                Chunk.model_validate(raw),
                scene_content_hash=node["content_hash"],
                retry=statuses.get(key) == "cancelled",
                queue_position=active,
            )
            active += 1


COMPOSITION_BUILD_FAILED = "The final video couldn't be assembled. Try again below."


def advance_or_record(conn: Any, queue: Queue, pid: UUID) -> bool:
    """Advance production without undoing the caller's work when the final video can't be
    assembled. A failure here used to roll back the scene chunk that had just finished,
    so the last scene to render showed "Couldn't render" for a composition error
    (2026-11-21). Now the chunk stays saved and the run shows a failed final video."""
    try:
        with conn.transaction():
            advance_production(conn, queue, pid)
        return True
    except Exception:
        logger.exception("Final video composition could not be built for project %s", pid)
        run = conn.execute(
            "SELECT id FROM generation_runs WHERE project_id=%s AND status='running' "
            "ORDER BY created_at DESC LIMIT 1",
            (pid,),
        ).fetchone()
        if run:
            conn.execute(
                "INSERT INTO project_events(project_id,event_type,payload) "
                "VALUES (%s,'composition_build_failed',%s)",
                (pid, Jsonb({"run_id": str(run["id"]), "message": COMPOSITION_BUILD_FAILED})),
            )
        return False


def build_failure(conn: Any, pid: UUID, run: dict[str, Any]) -> dict[str, Any] | None:
    """A failed composition build for a run that has no composition job yet."""
    if run["composition_hash"] or run["status"] != "running":
        return None
    event = conn.execute(
        "SELECT payload FROM project_events WHERE project_id=%s "
        "AND event_type='composition_build_failed' AND payload->>'run_id'=%s "
        "ORDER BY sequence DESC LIMIT 1",
        (pid, str(run["id"])),
    ).fetchone()
    if not event:
        return None
    return {"id": None, "status": "failed", "error": event["payload"]["message"]}


def advance_production(conn: Any, queue: Queue, pid: UUID) -> None:
    row = conn.execute(
        "SELECT s.*,r.composition_hash FROM production_snapshots s JOIN generation_runs r "
        "ON r.project_id=s.project_id AND r.id=s.run_id "
        "WHERE s.project_id=%s AND r.status='running'",
        (pid,),
    ).fetchone()
    if not row:
        return
    conn.execute(
        "INSERT INTO project_events(project_id,event_type,payload) "
        "VALUES (%s,'production_progress',%s)",
        (pid, Jsonb({"run_id": str(row["run_id"])})),
    )
    project = queue.project(conn, pid)
    if project["job_revision"] != row["document"]["revision"]:
        return
    queue_render_window(conn, queue, pid, row["graph"], revision=project["job_revision"])
    plates, scenes = {}, []
    doc = select_scenes(checked_document(row["document"]), row["selection"])
    for scene in doc.storyboard.scenes:
        node = row["graph"][scene.id]
        renders = []
        for key in node["keys"]:
            cached = conn.execute(
                "SELECT result FROM render_cache WHERE project_id=%s AND cache_key=%s", (pid, key)
            ).fetchone()
            if not cached:
                return
            renders.append(cached["result"])
        plates[scene.id] = node["keys"]
        scenes.append(
            {
                "scene_id": scene.id,
                "content_hash": scene.content_hash,
                "render_hash": content_hash(
                    {
                        "scene": scene.content_hash,
                        "motion": node.get("motion"),
                        "plates": node["keys"],
                        "narration": row["narration"],
                        "runtime": composition_runtime(),
                    }
                ),
                "evidence_label": node.get("evidence_label", scene.evidence_label),
                "production": {
                    "renderer": node.get("renderer"),
                    "template": node.get("template"),
                    "adapter_version": node.get("adapter_version"),
                    "presentation": node.get("presentation", "legacy"),
                    "quality": node.get("quality", "legacy"),
                    "parameters_hash": content_hash(scene.visual.params) if scene.visual else None,
                    "source_refs": [source.model_dump(mode="json") for source in scene.sources],
                    "duration_s": scene.narration.end - scene.narration.start,
                },
                "renders": renders,
            }
        )
    if not row["composition_hash"]:
        request, sources = build_composition(
            conn,
            pid,
            doc,
            ComposeRequest(draft_version=0, plates=plates, **row["narration"]),
            motions={
                sid: node["motion"] for sid, node in row["graph"].items() if node.get("motion")
            },
            profile_override="legacy" if row["estimate"].get("quality") == "preview" else None,
        )
        result = enqueue_composition(conn, queue, pid, request, sources)
        conn.execute(
            "UPDATE generation_runs SET composition_hash=%s WHERE id=%s",
            (result["content_hash"], row["run_id"]),
        )
        row["composition_hash"] = result["content_hash"]
    composition = conn.execute(
        "SELECT artifacts FROM compositions WHERE project_id=%s AND content_hash=%s",
        (pid, row["composition_hash"]),
    ).fetchone()
    if not composition["artifacts"]:
        return
    outputs = {}
    for name, identifier in composition["artifacts"].items():
        artifact = conn.execute(
            "SELECT id,sha256,tool_versions FROM artifacts WHERE project_id=%s AND id=%s",
            (pid, UUID(identifier)),
        ).fetchone()
        outputs[name] = {**artifact, "id": str(artifact["id"])}
    payload = manifest(row, scenes, outputs)
    cid = uuid4()
    conn.execute(
        "INSERT INTO candidates(id,project_id,generation_run_id,content_hash,manifest) "
        "VALUES (%s,%s,%s,%s,%s)",
        (cid, pid, row["run_id"], content_hash(payload), Jsonb(payload)),
    )
    conn.execute("UPDATE generation_runs SET status='complete' WHERE id=%s", (row["run_id"],))
    conn.execute("UPDATE projects SET status='final_review' WHERE id=%s", (pid,))
    conn.execute(
        "INSERT INTO project_events(project_id,event_type,payload) "
        "VALUES (%s,'candidate_ready',%s)",
        (pid, Jsonb({"candidate_id": str(cid), "content_hash": content_hash(payload)})),
    )


@router.get("/v1/projects/{project_id}/production")
def production(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        runs: Any = conn.execute(
            "SELECT r.*,s.selection,s.graph,s.estimate FROM generation_runs r "
            "JOIN production_snapshots s ON s.run_id=r.id AND s.project_id=r.project_id "
            "WHERE r.project_id=%s ORDER BY r.created_at DESC",
            (project_id,),
        ).fetchall()
        for run in runs:
            run["composition_job"] = conn.execute(
                "SELECT j.id,j.status,j.error FROM compositions c JOIN jobs j ON j.id=c.job_id "
                "WHERE c.project_id=%s AND c.content_hash=%s",
                (project_id, run["composition_hash"]),
            ).fetchone() or build_failure(conn, project_id, run)
            run["scenes"] = {}
            for sid, node in run.pop("graph").items():
                run["scenes"][sid] = [
                    conn.execute(
                        "SELECT id,status,error FROM jobs WHERE project_id=%s "
                        "AND spec->>'cache_key'=%s AND target_revision=%s "
                        "ORDER BY created_at DESC LIMIT 1",
                        (project_id, key, run["revision"]),
                    ).fetchone()
                    or (
                        None
                        if conn.execute(
                            "SELECT 1 FROM render_cache WHERE project_id=%s AND cache_key=%s",
                            (project_id, key),
                        ).fetchone()
                        else {"id": None, "status": "pending", "error": None}
                    )
                    for key in node["keys"]
                ]
        candidates = conn.execute(
            "SELECT id,content_hash FROM candidates WHERE project_id=%s ORDER BY created_at DESC",
            (project_id,),
        ).fetchall()
        from menumotion_api.scene_outcome import scene_outcome

        try:
            current = draft(conn, project_id, revision(conn, project_id))
        except ProjectNotFound:
            current = None
        outcomes = (
            [
                {
                    "scene_id": scene["id"],
                    **scene_outcome(
                        scene,
                        detailed=current["document"]["storyboard"].get("production_style")
                        == "detailed",
                    ),
                }
                for scene in current["document"]["storyboard"]["scenes"]
            ]
            if current
            else []
        )
        return {
            "project_status": project.status,
            "runs": runs,
            "candidates": candidates,
            "scene_outcomes": outcomes,
            "outcome_draft_version": current["version"] if current else None,
        }


@router.post("/v1/projects/{project_id}/production/{run_id}/cancel")
def cancel(
    project_id: UUID,
    run_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    queue: QueueDep,
) -> dict[str, bool]:
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        # A run paused by "Cancel operation" stays `cancelled` while the project is still
        # generating, so it can resume. Discarding it here is the only way back to the
        # storyboard to change settings and render again (2026-11-18).
        row: Any = conn.execute(
            "SELECT r.*,s.graph FROM generation_runs r JOIN production_snapshots s "
            "ON s.run_id=r.id "
            "AND s.project_id=r.project_id WHERE r.project_id=%s AND r.id=%s "
            "AND (r.status='running' OR (r.status='cancelled' AND %s))",
            (project_id, run_id, project.status == "generating"),
        ).fetchone()
        if not row:
            raise JobConflict("Run is not active")
        jobs: Any = conn.execute(
            "SELECT * FROM jobs WHERE project_id=%s AND revision=%s "
            "AND kind IN ('render_chunk','compose_video') "
            "AND status IN ('queued','leased') FOR UPDATE",
            (project_id, row["revision"]),
        ).fetchall()
        keys = {key for node in row["graph"].values() for key in node["keys"]}
        for job in jobs:
            if job["spec"].get("cache_key") not in keys and (
                job["kind"] != "compose_video"
                or job["spec"].get("content_hash") != row["composition_hash"]
            ):
                continue
            queue.end_attempt(conn, job, "cancelled")
            conn.execute(
                "UPDATE jobs SET status='cancelled',lease_until=NULL WHERE id=%s", (job["id"],)
            )
        conn.execute("UPDATE generation_runs SET status='cancelled' WHERE id=%s", (run_id,))
        conn.execute("UPDATE projects SET status='storyboard_review' WHERE id=%s", (project_id,))
        paused = control(conn, project_id)
        if paused["cancelled"]:
            # Clear the pause so Resume cannot requeue the discarded render's jobs.
            conn.execute(
                "INSERT INTO project_events(project_id,event_type,payload) "
                "VALUES (%s,'operation.control',%s)",
                (
                    project_id,
                    Jsonb(
                        {
                            "cancelled": False,
                            "generation": int(paused.get("generation", 0)) + 1,
                            "jobs": [],
                            "planning": [],
                            "runs": [],
                            "project_status": "storyboard_review",
                        }
                    ),
                ),
            )
        return {"cancelled": True}


# Explicit owner retry: renews the bounded attempt window. The attempt count is kept on
# purpose (job_attempts already holds attempts 1..n); see the retry test.
OWNER_RETRY_SET = (
    "UPDATE jobs SET status='queued',current_attempt_id=NULL,"
    "deadline=clock_timestamp()+interval '1 hour',"
    "available_at=clock_timestamp(),error=NULL "
)


STALE_RENDERER = (
    "This scene's renderer was updated after this render started, so retrying cannot "
    "work. Cancel the operation, choose Discard render and edit storyboard, then click "
    "Render again."
)


@router.post("/v1/projects/{project_id}/production/{run_id}/retry/{scene_id}")
def retry_scene(
    project_id: UUID,
    run_id: UUID,
    scene_id: str,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    queue: QueueDep,
) -> dict[str, bool]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        row: Any = conn.execute(
            "SELECT s.graph,r.revision,r.composition_hash FROM production_snapshots s "
            "JOIN generation_runs r ON r.id=s.run_id "
            "WHERE s.project_id=%s AND s.run_id=%s AND r.status='running'",
            (project_id, run_id),
        ).fetchone()
        if not row or scene_id not in row["graph"]:
            raise JobConflict("Active scene not found")
        node = row["graph"][scene_id]
        if node.get("adapter_version") and node["adapter_version"] != (
            get_adapter(node["renderer"]).version
        ):
            # The run's plan is immutable, and the rebuilt renderer refuses jobs stamped
            # with its old version, so re-queuing them can only fail again.
            raise JobConflict(STALE_RENDERER)
        for key in node["keys"]:
            # Explicit owner retry renews the bounded queue attempt window. The attempt
            # count is kept: job_attempts already holds attempts 1..n, and resetting the
            # count made the next lease insert a duplicate attempt number, which aborted
            # every lease for the project (503 loop). One retry = one more attempt.
            conn.execute(
                OWNER_RETRY_SET
                + "WHERE project_id=%s AND spec->>'cache_key'=%s AND status='failed' "
                "AND target_revision=%s",
                (project_id, key, row["revision"]),
            )
        if row["composition_hash"] is None:
            # "Retry final video" after the composition itself couldn't be built: build it
            # again. If scenes are still rendering this only re-queues the render window.
            advance_or_record(conn, queue, project_id)
            return {"retried": True}
        stale = conn.execute(
            "SELECT j.id FROM jobs j JOIN compositions c ON c.job_id=j.id "
            "JOIN generation_runs r ON r.project_id=c.project_id "
            "AND r.composition_hash=c.content_hash "
            "WHERE r.id=%s AND j.project_id=%s AND j.status='failed' "
            "AND j.spec->'composition'->>'runtime' IS DISTINCT FROM %s",
            (run_id, project_id, composition_runtime()),
        ).fetchone()
        if stale:
            # The failed job was stamped by an older composition runtime (images were
            # rebuilt since). Re-queuing it would fail validation forever, so build a
            # fresh composition with the current runtime instead.
            conn.execute("UPDATE generation_runs SET composition_hash=NULL WHERE id=%s", (run_id,))
            advance_production(conn, queue, project_id)
            return {"retried": True}
        conn.execute(
            OWNER_RETRY_SET + "WHERE project_id=%s AND id IN (SELECT c.job_id FROM compositions c "
            "JOIN generation_runs r ON r.project_id=c.project_id "
            "AND r.composition_hash=c.content_hash "
            "WHERE r.id=%s) AND status='failed' AND target_revision=%s",
            (project_id, run_id, row["revision"]),
        )
        return {"retried": True}


@router.get("/v1/projects/{project_id}/candidates/{candidate_id}")
def get_candidate(
    project_id: UUID, candidate_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        row = conn.execute(
            "SELECT * FROM candidates WHERE project_id=%s AND id=%s", (project_id, candidate_id)
        ).fetchone()
        if not row:
            raise ProjectNotFound("Candidate not found")
        return dict(row)


@router.get("/v1/projects/{project_id}/candidates/{candidate_id}/video.mp4")
def candidate_video(
    project_id: UUID,
    candidate_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    candidate = get_candidate(project_id, candidate_id, profile, store)
    with store.connection() as conn:
        row: Any = conn.execute(
            "SELECT composition_hash FROM generation_runs WHERE project_id=%s AND id=%s",
            (project_id, candidate["generation_run_id"]),
        ).fetchone()
    return get_composition(
        project_id, row["composition_hash"], "video.mp4", profile, store, range_header
    )
