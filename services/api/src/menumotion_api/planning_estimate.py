"""Milestone progress and explicitly approximate timing, without timer-driven completion."""

import re
from datetime import UTC, datetime
from statistics import median
from typing import Any
from uuid import UUID

# Relative work weights stay fixed so new timing samples cannot move progress backwards.
STEPS = (
    ("evidence", 35, 25),  # seconds per evidence batch
    ("key_topics", 5, 30),
    ("scenes", 40, 180),
    ("lab", 10, 90),
    ("page", 6, 60),
    ("checks", 3, 20),
    ("save", 1, 5),
)
GATEWAY_STEPS = {
    "evidence_pack": "evidence",
    "key_claims": "key_topics",
    "figure_analysis": "key_topics",
    "combined_plan": "scenes",
    "lab_spec": "lab",
    "page_spec": "page",
}


def stage_for(handoff: dict[str, Any]) -> str:
    if handoff.get("failure"):
        stage = str(handoff["failure"]["stage"])
        return "key_topics" if stage == "figure_analysis" else stage
    message = handoff.get("message") or ""
    for prefix, stage in (
        ("Selecting key topics", "key_topics"),
        ("Inspecting paper figures", "key_topics"),
        ("Planning selected outputs", "key_topics"),
        ("Writing video scene", "scenes"),
        ("Planning interactive lab", "lab"),
        ("Writing research page", "page"),
        ("Checking storyboard", "checks"),
        ("Shortening on-screen", "checks"),
        ("Fixing scenes", "checks"),
        ("Saving storyboard draft", "save"),
    ):
        if message.startswith(prefix):
            return stage
    return "evidence"


def summarize(
    handoff: dict[str, Any],
    outputs: dict[str, bool],
    samples: dict[str, list[float]],
    now: datetime,
) -> dict[str, Any]:
    steps = [step for step in STEPS if step[0] not in {"lab", "page"} or outputs.get(step[0], True)]
    stage = stage_for(handoff)
    active = next((i for i, step in enumerate(steps) if step[0] == stage), 0)
    status = handoff.get("status")
    running = status == "running"
    done = status == "succeeded"
    batch = re.search(r"batch (\d+) of (\d+)", handoff.get("message") or "")
    total_batches = int(batch[2]) if batch and int(batch[2]) > 0 else None
    completed_batches = min(int(batch[1]), total_batches) if batch and total_batches else 0
    fraction = completed_batches / total_batches if stage == "evidence" and total_batches else 0
    shot = re.search(r"Writing video scene (\d+) of (\d+)", handoff.get("message") or "")
    if stage == "scenes" and shot and int(shot[2]) > 0:
        fraction = min(1.0, max(0, int(shot[1]) - 1) / int(shot[2]))
    completed_weight = sum(step[1] for step in steps[:active]) + steps[active][1] * fraction
    percent = 100 if done else min(99, int(100 * completed_weight / sum(s[1] for s in steps)))
    if status == "queued":
        percent = 0
    updated = handoff.get("updated_at")
    elapsed = max(0.0, (now - updated).total_seconds()) if running and updated else 0.0
    durations = {
        name: float(median(samples[name])) if samples.get(name) else float(default)
        for name, _, default in steps
    }
    current_duration = durations[steps[active][0]]
    scene_duration = None
    if stage == "scenes" and shot and int(shot[2]) > 0:
        scene_duration = (
            float(median(samples["scene_detail"])) if samples.get("scene_detail") else 45.0
        )
        current_duration = scene_duration * max(0, int(shot[2]) - int(shot[1]) + 1)
    known = stage != "evidence" or total_batches is not None
    if stage == "evidence" and total_batches:
        # Progress timestamps reset after each batch, so elapsed is within the next batch.
        current_duration *= total_batches - completed_batches
    over_estimate = (
        running
        and known
        and elapsed > (scene_duration if scene_duration is not None else current_duration)
        and not (stage == "evidence" and total_batches == completed_batches)
    )
    remaining = None
    if done:
        remaining = 0
    elif running and known and not over_estimate:
        remaining = round(
            max(0.0, current_duration - elapsed)
            + sum(durations[name] for name, _, _ in steps[active + 1 :])
        )
    return {
        "percentage": percent,
        "remaining_seconds": remaining,
        "over_estimate": over_estimate,
        "basis": "recent_runs" if any(samples.values()) else "initial_estimate",
    }


def planning_estimate(
    conn: Any, project_id: UUID, handoff: dict[str, Any], outputs: dict[str, bool]
) -> dict[str, Any]:
    samples: dict[str, list[float]] = {}
    if handoff["status"] == "running":
        # Only the same owner's recent successful calls on the current model/provider.
        # Ignore fixtures and cache hits: they do not measure inference duration.
        rows = conn.execute(
            "WITH route AS (SELECT provider,model FROM llm_calls WHERE project_id=%s "
            "AND NOT is_simulated ORDER BY created_at DESC LIMIT 1) "
            "SELECT r.stage,r.idempotency_key,"
            "extract(epoch FROM(r.finished_at-r.created_at)) AS seconds "
            "FROM llm_requests r JOIN projects p ON p.id=r.project_id "
            "WHERE r.status='succeeded' AND r.finished_at>now()-interval '30 days' "
            "AND p.owner_id=(SELECT owner_id FROM projects WHERE id=%s) "
            "AND EXISTS (SELECT 1 FROM llm_calls c,route WHERE c.request_id=r.id "
            "AND c.provider=route.provider AND c.model=route.model AND NOT c.is_simulated) "
            "ORDER BY r.finished_at DESC LIMIT 100",
            (project_id, project_id),
        ).fetchall()
        for row in rows:
            stage = GATEWAY_STEPS.get(row["stage"])
            if stage == "scenes" and "-scene-" in row.get("idempotency_key", ""):
                stage = "scene_detail"
            seconds = float(row["seconds"])
            if stage and 0 < seconds <= 600:
                samples.setdefault(stage, []).append(seconds)
    return summarize(handoff, outputs, samples, datetime.now(UTC))
