"""Synthetic timing, recovery, ownership and concurrent author choices; no model calls."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from menumotion_agent.composition import Segment
from menumotion_api.planner.generated_video import check_saved_timing
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_api.revisions import DraftPatch, append_revision, mutate, read_draft
from menumotion_api.video_duration import (
    DurationResolution,
    duration_problem,
    duration_selection,
    read_duration,
    require_duration,
    resolve_duration,
    timing_status,
)
from menumotion_pipeline.queue import JobConflict
from scripts.check_local_revisions import fixture_document, seed_review_fixture
from test_intake_integration import PROFILE


def scene_document(seconds: float = 60, source: str = "script") -> Any:
    doc = fixture_document(uuid4())
    doc["storyboard"]["scenes"][0]["narration"].update(
        start=0,
        end=seconds,
        source=source,
        text="Synthetic speech.",
    )
    return checked_document(sealed_document(doc, 1, None))


def selection(target: int | None = 60) -> dict[str, Any]:
    return {"target_seconds": target, "video_text": "Scientific video.", "resolution_id": None}


@pytest.mark.parametrize(
    ("source", "speech", "ready", "composed"),
    [
        ("script", 45, True, 60),
        ("script", 70, False, 60),
        ("voiceover", 70, False, 70),
        ("voiceover", 50, False, 50),
    ],
)
def test_actual_speech_and_composition_both_respect_the_selected_total(
    source: str,
    speech: float,
    ready: bool,
    composed: float,
) -> None:
    result = timing_status(
        selection(),
        scene_document(source=source),
        [
            Segment(start=0, end=speech, text="Synthetic speech."),
        ],
    )
    assert result["ready"] is ready
    assert result["composition_seconds"] == composed
    assert result["narration_end_seconds"] == speech
    if source == "script" and not ready:
        assert "avoid cutting speech" in result["problems"][0]


def test_frame_rounding_is_included_at_the_duration_boundary() -> None:
    assert timing_status(selection(), scene_document(63), [])["ready"]
    rounded = timing_status(selection(), scene_document(63.001), [])
    assert not rounded["ready"] and rounded["composition_seconds"] > 63


def test_recording_gaps_are_removed_when_clips_are_concatenated() -> None:
    first = scene_document(20).model_dump(mode="json")
    second = deepcopy(first["storyboard"]["scenes"][0])
    second["id"] = "s02"
    second["narration"].update(start=25, end=65)
    first["storyboard"]["scenes"].append(second)
    result = timing_status(
        selection(),
        checked_document(sealed_document(first, 1, None)),
        [
            Segment(start=0, end=10, text="Synthetic speech."),
            Segment(start=25, end=65, text="Synthetic speech."),
        ],
    )
    assert result["ready"] and result["composition_seconds"] == 60
    assert result["narration_end_seconds"] == 65


def test_missing_voice_and_unknown_targets_are_not_reported_as_zero() -> None:
    unknown = timing_status(selection(None), scene_document(), [])
    assert unknown["target_seconds"] is None and unknown["narration_end_seconds"] is None
    missing = timing_status(selection(), scene_document(source="voiceover"), [])
    assert not missing["ready"] and missing["composition_seconds"] is None


def test_final_video_duration_uses_the_same_inclusive_tolerance() -> None:
    assert duration_problem(63, 60, "Rendered video") is None
    assert "Rendered video" in (duration_problem(63.04, 60, "Rendered video") or "")


def test_selected_speech_cannot_disappear_when_its_start_does_not_match() -> None:
    result = timing_status(
        selection(),
        scene_document(),
        [
            Segment(start=5, end=15, text="Synthetic speech."),
        ],
    )
    assert not result["ready"] and "no matching scene start" in result["problems"][0]


def test_render_and_composition_preflight_fail_before_render_inputs_are_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api import compose, production

    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = {
        "id": 1,
        "payload": {**selection(160), "video_text": "Create a 160-second video."},
    }
    inputs = MagicMock()
    monkeypatch.setattr(production, "bind_visual_inputs", inputs)
    doc = scene_document()
    with pytest.raises(JobConflict, match="Composition timeline"):
        production.graph_estimate(conn, MagicMock(), uuid4(), doc)
    inputs.assert_not_called()
    with pytest.raises(JobConflict, match="Composition timeline"):
        compose.build_composition(
            conn,
            uuid4(),
            doc,
            compose.ComposeRequest(
                draft_version=1,
                plates={doc.storyboard.scenes[0].id: []},
            ),
        )


def test_actual_composition_overrun_is_refused_before_artifacts_are_retained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api import compose
    from test_composition import request

    fake = MagicMock()
    conn = fake.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = {
        "id": 1,
        "payload": selection(),
    }
    queue = MagicMock()
    queue.locked_attempt.return_value = (
        {
            "kind": "compose_video",
            "project_id": uuid4(),
            "spec": {"composition": request().model_dump(mode="json")},
        },
        {"staging_key": "synthetic"},
    )
    monkeypatch.setattr(compose, "read_object", lambda *args: b"synthetic")
    monkeypatch.setattr(compose, "validate_outputs", lambda *args: ({}, {"duration_s": 70}))
    with pytest.raises(JobConflict, match="Rendered video"):
        compose.complete_composition(uuid4(), "synthetic", queue, fake)
    fake.store.put_object.assert_not_called()


def test_verified_speech_supersedes_the_word_rate_estimate_during_recovery() -> None:
    from menumotion_api.ai_voice import narration_lines
    from test_generated_video import store

    doc = scene_document().model_dump(mode="json")
    doc["storyboard"]["scenes"][0]["narration"]["text"] = "word " * 200
    fake = store()

    def execute(query: str, *args: Any) -> MagicMock:
        row: dict[str, Any] = (
            {
                "spec": {"lines": narration_lines(doc)},
                "report": {
                    "segments": [
                        {"start": 0, "end": 58, "text": "word " * 200},
                    ]
                },
            }
            if "FROM ai_voices" in query
            else {"id": 1, "payload": selection()}
        )
        return MagicMock(fetchone=MagicMock(return_value=row))

    fake.connection.return_value.__enter__.return_value.execute.side_effect = execute
    check_saved_timing(doc, fake, uuid4(), LOCAL_USER_ID)


def test_measured_natural_voice_overrun_is_visible_on_the_retimed_draft(core: ProjectStore) -> None:
    from menumotion_api.ai_voice import retime_draft
    from menumotion_api.voice_timeline import natural_layout, natural_lines

    project, current = review_project(core)
    scenes = deepcopy(current["document"]["storyboard"]["scenes"])
    scenes[0]["narration"].update(start=0, end=30)
    second = deepcopy(scenes[0])
    second["id"] = "s02"
    second["narration"].update(start=30, end=60)
    scenes.append(second)
    current = mutate(
        project,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=current["base_revision"],
            expected_version=current["version"],
            patch={"storyboard": {"scenes": scenes}},
        ),
        "patch",
    )
    resolve_duration(project, resolution(current), PROFILE, core)
    lines = natural_lines(current["document"])
    timeline = natural_layout(lines, {s["scene_id"]: 38 for s in lines})
    with core.connection() as conn:
        assert retime_draft(conn, project, lines, timeline)
    result = read_duration(project, PROFILE, core)
    assert result["composition_seconds"] == pytest.approx(77.6)
    assert not result["ready"] and "60 s" in result["problems"][0]
    assert result["draft_version"] == current["version"] + 1


def review_project(core: ProjectStore) -> tuple[UUID, dict[str, Any]]:
    project = core.create("Synthetic duration recovery", is_fixture=True)
    seed_review_fixture(core, project.id)
    current = read_draft(project.id, PROFILE, core)
    scenes = deepcopy(current["document"]["storyboard"]["scenes"])
    scenes[0]["narration"].update(start=0, end=60)
    updated = mutate(
        project.id,
        LOCAL_USER_ID,
        core,
        uuid4().hex,
        DraftPatch(
            base_revision=current["base_revision"],
            expected_version=current["version"],
            patch={"storyboard": {"scenes": scenes}},
        ),
        "patch",
    )
    return project.id, updated


def resolution(
    current: dict[str, Any], target: int = 60, previous: int | None = None
) -> DurationResolution:
    return DurationResolution(
        base_revision=current["base_revision"],
        expected_version=current["version"],
        expected_resolution_id=previous,
        target_seconds=target,
        video_text=f"Create a {target}-second cinematic scientific video.",
    )


def test_resolution_preserves_frozen_intake_and_draft_history(core: ProjectStore) -> None:
    from menumotion_api.intake import IntakeStart, start_intake
    from menumotion_pipeline.queue import Queue
    from test_intake_integration import seed, start_round

    project, upload, _, _ = seed(core)
    start_intake(
        project, IntakeStart(upload_id=upload), PROFILE, Queue(core.settings.database_url), core
    )
    start_round(project, core)
    with core.connection() as conn:
        frozen = conn.execute(
            "SELECT document FROM frozen_intakes WHERE project_id=%s", (project,)
        ).fetchone()
        conn.execute("UPDATE projects SET status='storyboard_review' WHERE id=%s", (project,))
        append_revision(conn, project, fixture_document(project), None)
    original = read_draft(project, PROFILE, core)
    result = resolve_duration(project, resolution(original, 160), PROFILE, core)
    assert read_draft(project, PROFILE, core) == original
    from menumotion_api.intake import read_intake

    view = read_intake(project, PROFILE, core)
    assert view["duration_resolution"]["target_seconds"] == 160
    assert view["report"]["video"]["target_duration_s"] != 160  # Historical report retained.
    with core.connection() as conn:
        assert (
            conn.execute(
                "SELECT document FROM frozen_intakes WHERE project_id=%s", (project,)
            ).fetchone()
            == frozen
        )
        effective = duration_selection(conn, project)
        assert (
            effective["target_seconds"] == 160
            and effective["resolution_id"] == result["resolution_id"]
        )
        count = conn.execute(
            "SELECT count(*) AS n FROM project_revisions WHERE project_id=%s", (project,)
        ).fetchone()
        assert count is not None and count["n"] == 1


def test_duration_recovery_and_scoped_generation_use_the_same_selection(core: ProjectStore) -> None:
    project, current = review_project(core)
    resolved = resolve_duration(project, resolution(current), PROFILE, core)
    assert (
        resolve_duration(project, resolution(current), PROFILE, core) == resolved
    )  # response replay
    status = read_duration(project, PROFILE, core)
    assert status["ready"] and status["target_seconds"] == status["composition_seconds"] == 60
    assert read_draft(project, PROFILE, core) == current
    check_saved_timing(current["document"], core, project, LOCAL_USER_ID)
    body = resolution(current, 160, resolved["resolution_id"])
    resolve_duration(project, body, PROFILE, core)
    with pytest.raises(ProjectConflict, match="Planned scenes"):
        check_saved_timing(current["document"], core, project, LOCAL_USER_ID)
    with core.connection() as conn, pytest.raises(JobConflict, match="Composition timeline"):
        require_duration(conn, project, checked_document(current["document"]), [])


def test_resolution_rejects_conflicting_text_foreign_owner_and_stale_drafts(
    core: ProjectStore,
) -> None:
    project, current = review_project(core)
    body = resolution(current)
    foreign = LocalProfile(user_id=uuid4(), reviewer_name="Other owner")
    with pytest.raises(ProjectNotFound):
        resolve_duration(project, body, foreign, core)
    with pytest.raises(ProjectNotFound):
        read_duration(project, foreign, core)
    conflicting = body.model_copy(update={"video_text": "Create a 160-second video."})
    with pytest.raises(ProjectConflict, match="60 s.*160 s"):
        resolve_duration(project, conflicting, PROFILE, core)
    stale = body.model_copy(update={"expected_version": current["version"] - 1})
    with pytest.raises(HTTPException):
        resolve_duration(project, stale, PROFILE, core)
    with core.connection() as conn:
        assert duration_selection(conn, project)["resolution_id"] is None


def test_concurrent_duration_choices_and_inflight_render_are_protected(core: ProjectStore) -> None:
    project, current = review_project(core)

    def choose(target: int) -> str:
        try:
            resolve_duration(project, resolution(current, target), PROFILE, core)
            return "saved"
        except ProjectConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(choose, (60, 160))) == ["conflict", "saved"]
    with core.connection() as conn:
        effective = duration_selection(conn, project)
        conn.execute("UPDATE projects SET status='generating' WHERE id=%s", (project,))
    with pytest.raises(ProjectConflict, match="reviewing"):
        resolve_duration(
            project, resolution(current, 120, effective["resolution_id"]), PROFILE, core
        )


def test_measured_voice_overrun_blocks_render_not_scene_regeneration() -> None:
    """A long measured voice is for the author to resolve before Render; regenerating
    a scene's animation cannot change it, so regeneration proceeds."""
    from menumotion_api.ai_voice import narration_lines
    from test_generated_video import store

    doc = scene_document().model_dump(mode="json")
    fake = store()

    def execute(query: str, *args: Any) -> MagicMock:
        row: dict[str, Any] = (
            {
                "spec": {"lines": narration_lines(doc)},
                "report": {
                    "segments": [
                        {
                            "start": 0,
                            "end": 90,
                            "text": doc["storyboard"]["scenes"][0]["narration"]["text"],
                        }
                    ]
                },
            }
            if "FROM ai_voices" in query
            else {"id": 1, "payload": selection()}
        )
        return MagicMock(fetchone=MagicMock(return_value=row))

    fake.connection.return_value.__enter__.return_value.execute.side_effect = execute
    check_saved_timing(doc, fake, uuid4(), LOCAL_USER_ID)  # No ProjectConflict.
