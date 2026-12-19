"""Offline production gates, graph identities and deterministic candidate manifests."""

from copy import deepcopy
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest
from menumotion_api.previews import still_chunk
from menumotion_api.production import (
    approval_warnings,
    graph_estimate,
    manifest,
    select_scenes,
)
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_pipeline.queue import JobConflict
from scripts.check_local_revisions import fixture_document

from menumotion_specs.canonical import content_hash


def document() -> Any:
    raw = fixture_document(uuid4())
    template = raw["storyboard"]["scenes"][0]
    scenes = []
    for i in range(5):
        scene = deepcopy(template)
        scene["id"] = f"scene-{i + 1}"
        scene["evidence_label"] = "illustration"
        scene["narration"] = {"source": "silent", "text": "", "start": i * 25, "end": (i + 1) * 25}
        scene["visual"] = {
            "adapter": "compositor",
            "template": "reference_card@1",
            "params": {"colour": i},
        }
        scenes.append(scene)
    raw["storyboard"]["scenes"] = scenes
    return checked_document(sealed_document(raw, 1, None))


@pytest.mark.parametrize("severity", ["critical", "error"])
def test_project_level_plan_findings_block(severity: str) -> None:
    assert approval_warnings(
        SimpleNamespace(is_fixture=True, status="storyboard_review"),
        {"stale": False},
        {"blocking": True, "project_issues": [{"severity": severity}]},
    )


def test_author_omission_violation_clears_once_its_scene_is_removed() -> None:
    project = SimpleNamespace(is_fixture=True, status="storyboard_review")
    plan = {
        "blocking": True,
        "project_issues": [
            {
                "code": "coverage_author_omission_violated",
                "severity": "error",
                "message": "Limitations is covered even though the author asked to leave it out.",
                "field_path": "coverage/limitations",
            }
        ],
        "validated_plan": {"coverage": [{"element": "limitations", "scene_ids": ["s10"]}]},
    }

    def current(*ids: str) -> dict[str, Any]:
        return {"stale": False, "document": {"storyboard": {"scenes": [{"id": i} for i in ids]}}}

    assert approval_warnings(project, current("s1", "s10"), plan) == [
        "Resolve blocking plan issues before approval: Limitations is covered even though "
        "the author asked to leave it out. Remove scene s10 to leave it out."
    ]
    assert approval_warnings(project, current("s1"), plan) == []


def test_other_project_findings_stay_blocking_and_are_named() -> None:
    warnings = approval_warnings(
        SimpleNamespace(is_fixture=True, status="storyboard_review"),
        {"stale": False, "document": {"storyboard": {"scenes": []}}},
        {"project_issues": [{"severity": "critical", "message": "Numbers disagree."}]},
    )
    assert warnings == ["Resolve blocking plan issues before approval: Numbers disagree."]


def test_fixed_item_findings_no_longer_block_but_current_ones_do() -> None:
    project = SimpleNamespace(is_fixture=True, status="storyboard_review")
    stale_plan = {
        "blocking": True,
        "issues": [{"severity": "error", "field_path": "lab/chapters/6/unsupported_request"}],
        "project_issues": [{"severity": "warning"}],
    }
    fixed = {"stale": False, "document": {"lab": {"chapters": [{"id": "l7", "unresolved": []}]}}}
    assert approval_warnings(project, fixed, stale_plan) == []
    still = {
        "stale": False,
        "document": {"lab": {"chapters": [{"id": "l7", "unresolved": [{"severity": "error"}]}]}},
    }
    assert approval_warnings(project, still, stale_plan) == [
        "Resolve blocking issues on chapter l7"
    ]


def test_stale_and_nonfixture() -> None:
    assert approval_warnings(
        SimpleNamespace(is_fixture=False, status="storyboard_review"),
        {"stale": True},
        {"blocking": False},
    )


@pytest.mark.parametrize(
    ("status", "message"),
    [
        ("generating", "already approved and rendering is in progress"),
        ("final_review", "Open final review to approve the finished video"),
        ("planning", "current state: planning"),
    ],
)
def test_approval_explains_the_actual_project_state(status: str, message: str) -> None:
    warnings = approval_warnings(
        SimpleNamespace(is_fixture=False, is_published=True, status=status),
        {"stale": False},
        {"project_issues": []},
    )
    assert len(warnings) == 1 and message in warnings[0]


def test_no_project_spending_limit() -> None:
    # Owner decision 2026-11-12 (plan 5.6.5): production is never refused for cost.
    import menumotion_api.production as production

    assert not hasattr(production, "budget_check")
    assert not hasattr(production, "check_budget")


class Cache:
    def __init__(self, cached: bool):
        self.cached = cached

    def execute(self, *args: Any) -> Any:
        return self

    def fetchone(self) -> Any:
        return {"exists": True} if self.cached else None


def test_selection_and_final_cache_reuse() -> None:
    doc = document()
    selected = select_scenes(doc, ["scene-5", "scene-2", "scene-3"])
    assert [s.id for s in selected.storyboard.scenes] == ["scene-2", "scene-3", "scene-5"]
    assert sum(s.narration.end - s.narration.start for s in selected.storyboard.scenes) == 75
    first = graph_estimate(Cache(False), None, uuid4(), selected, quality="final")  # type: ignore[arg-type]
    reused = graph_estimate(Cache(True), None, uuid4(), selected, quality="final")  # type: ignore[arg-type]
    assert first["render_seconds"] > 0
    assert reused["render_seconds"] == 0
    assert first["pool"] == "cpu" and first["priced_microusd"] == 0
    assert set(first["graph"]) == {"scene-2", "scene-3", "scene-5"}
    node = first["graph"]["scene-2"]
    assert node["keys"] == reused["graph"]["scene-2"]["keys"]
    assert node["chunks"][0]["spec"]["quality"] == "final"
    edited = selected.model_copy(
        update={
            "storyboard": selected.storyboard.model_copy(
                update={
                    "scenes": [
                        selected.storyboard.scenes[0].model_copy(
                            update={"content_hash": "sha256:" + "a" * 64}
                        ),
                        *selected.storyboard.scenes[1:],
                    ]
                }
            )
        }
    )
    changed = graph_estimate(Cache(False), None, uuid4(), edited, quality="final")  # type: ignore[arg-type]
    assert changed["graph"]["scene-2"]["keys"] != node["keys"]
    assert changed["graph"]["scene-3"]["keys"] == first["graph"]["scene-3"]["keys"]
    with pytest.raises(JobConflict):
        select_scenes(doc, ["missing"])


def test_manifest_determinism() -> None:
    snapshot = {"document": document().model_dump(mode="json")}
    a = manifest(
        snapshot,
        [{"scene_id": "s", "evidence_label": "illustration"}],
        {"video.mp4": {"sha256": "x", "tool_versions": {"ffmpeg": "7"}}},
    )
    b = manifest(
        snapshot,
        [{"evidence_label": "illustration", "scene_id": "s"}],
        {"video.mp4": {"tool_versions": {"ffmpeg": "7"}, "sha256": "x"}},
    )
    assert content_hash(a) == content_hash(b)
    b["composition"]["video.mp4"]["sha256"] = "y"
    assert content_hash(a) != content_hash(b)


def test_stale_version_is_refused_before_work() -> None:
    from fastapi import HTTPException
    from menumotion_api.production import Approval
    from menumotion_api.revisions import precondition

    with pytest.raises(HTTPException) as error:
        precondition(
            Cache(False),
            uuid4(),
            Approval(base_revision=1, expected_version=1),
            {
                "version": 2,
                "base_revision": 1,
                "current_revision": 1,
                "stale": False,
                "document": {},
            },
        )
    assert error.value.status_code == 409
    assert isinstance(error.value.detail, dict)
    assert error.value.detail["code"] == "stale_draft"


@pytest.mark.parametrize(
    "unsaved,blocking,fixture", [(True, False, True), (False, True, True), (False, False, False)]
)
def test_prepare_refuses_unsafe_approval(
    monkeypatch: pytest.MonkeyPatch, unsaved: bool, blocking: bool, fixture: bool
) -> None:
    import menumotion_api.production as production

    doc = document().model_dump(mode="json")
    project = SimpleNamespace(is_fixture=fixture, status="storyboard_review", job_revision=1)
    store: Any = SimpleNamespace(lock_project=lambda *args: project)
    monkeypatch.setattr(production, "revision", lambda *args: {"revision": 1, "document": doc})
    monkeypatch.setattr(
        production,
        "draft",
        lambda *args: {
            "version": 0,
            "base_revision": 1,
            "current_revision": 1,
            "stale": False,
            "document": doc,
        },
    )
    findings = [{"severity": "critical", "code": "numeric_conflict"}] if blocking else []
    plan = {"blocking": blocking, "project_issues": findings}
    monkeypatch.setattr(production, "read_plan", lambda *args: {"document": plan})
    with pytest.raises(JobConflict):
        production.prepare(
            Cache(False),
            store,
            uuid4(),
            uuid4(),
            production.Approval(
                base_revision=1,
                expected_version=0,
                dirty_unsaved=unsaved,
            ),
        )


def test_reservation_precedes_queue_and_overcap_queues_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import nullcontext

    import menumotion_api.production as production

    doc = document()
    calls: list[str] = []

    class Connection:
        def execute(self, query: str, *args: Any) -> Any:
            calls.append("reserve" if "INSERT INTO production_snapshots" in query else "sql")
            return self

        def fetchone(self) -> None:
            return None

    conn = Connection()
    store: Any = SimpleNamespace(connection=lambda: nullcontext(conn))
    monkeypatch.setattr(
        production,
        "prepare",
        lambda *args: (
            {"revision": 1, "document": doc.model_dump(mode="json")},
            {"dirty": False},
            doc,
        ),
    )
    monkeypatch.setattr(
        production,
        "graph_estimate",
        lambda *args, **kwargs: {
            "priced_microusd": 0,
            "graph": {
                "s": {
                    "chunks": [
                        {
                            "spec": still_chunk(Cache(False), uuid4(), doc.storyboard.scenes[0])[
                                0
                            ].spec.model_dump(mode="json"),
                            "start_frame": 0,
                            "end_frame": 1,
                        }
                    ],
                    "content_hash": doc.storyboard.scenes[0].content_hash,
                }
            },
        },
    )
    monkeypatch.setattr(
        production, "queue_render_window", lambda *args, **kwargs: calls.append("queue")
    )
    monkeypatch.setattr(production, "advance_production", lambda *args: calls.append("advance"))
    monkeypatch.setattr(production, "narration_artifact", lambda *args: None)
    body = production.Approval(base_revision=1, expected_version=0)
    profile: Any = SimpleNamespace(user_id=uuid4())
    queue: Any = None
    production.approve(uuid4(), body, profile, store, queue)
    assert calls.index("reserve") < calls.index("queue") < calls.index("advance")


def test_batch_render_deadlines_grow_with_queue_position() -> None:
    from types import SimpleNamespace as NS

    from menumotion_api.render_jobs import MAX_JOB_SECONDS, render_deadline

    chart = NS(spec=NS(adapter="matplotlib"))
    manim = NS(spec=NS(adapter="manim"))
    assert render_deadline(chart) == 120  # type: ignore[arg-type]
    assert render_deadline(chart, 44) == 120 + 44 * 30  # type: ignore[arg-type]
    assert render_deadline(manim, 1) > render_deadline(manim)  # type: ignore[arg-type]
    assert render_deadline(chart, 10_000) == MAX_JOB_SECONDS  # type: ignore[arg-type]


def test_approval_rechecks_the_current_draft_instead_of_stale_scene_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.production as production

    project = SimpleNamespace(is_fixture=True, status="storyboard_review")
    stale = {"severity": "error", "code": "sketch_figure_binding"}
    doc = {"storyboard": {"scenes": [{"id": "s4", "unresolved": [stale]}]}}
    monkeypatch.setattr(production, "current_item_issues", lambda document: {})
    assert approval_warnings(project, {"stale": False, "document": doc}, {}) == []
    monkeypatch.setattr(production, "current_item_issues", lambda document: {"scenes/0": [stale]})
    assert approval_warnings(project, {"stale": False, "document": doc}, {}) == [
        "Resolve blocking issues on scene s4"
    ]


def test_current_item_issues_runs_on_a_real_draft() -> None:
    from menumotion_api.production import current_item_issues

    draft = document().model_dump(mode="json")
    for scene in draft["storyboard"]["scenes"]:
        scene["narration"]["text"] = "Narration."
    grouped = current_item_issues(draft)
    assert all(key.startswith(("scenes/", "lab/chapters/")) for key in grouped)


def test_preview_candidate_is_identified_and_cannot_receive_final_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock

    import menumotion_api.final_review as final_review
    from menumotion_api.profile import LocalProfile
    from menumotion_api.projects import ProjectConflict

    snapshot = {
        "document": {"revision": 2, "content_hash": "source"},
        "estimate": {"quality": "preview"},
    }
    preview = manifest(snapshot, [], {})
    assert preview["render_quality"] == "preview"
    assert manifest({"document": snapshot["document"]}, [], {})["render_quality"] == "final"
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = None
    issues = final_review.composition_issues(
        conn, {"project_id": uuid4(), "generation_run_id": uuid4(), "manifest": preview}
    )
    assert issues[0]["code"] == "preview_render" and issues[0]["severity"] == "error"
    store = MagicMock()
    monkeypatch.setattr(final_review, "in_final_review", lambda *args: None)
    monkeypatch.setattr(
        final_review, "review", lambda *args: {"all_accepted": True, "blocking_issues": issues}
    )
    with pytest.raises(ProjectConflict, match="open problems"):
        final_review.final_approve(
            uuid4(), LocalProfile(user_id=uuid4(), reviewer_name="Reviewer"), store
        )
    store.connection.return_value.__enter__.return_value.execute.assert_not_called()


class EventConn:
    """Records SQL; a savepoint that rolls back the work done inside it on error."""

    def __init__(self, run_id: str, event: dict[str, Any] | None = None) -> None:
        self.run_id, self.event, self.rolled_back = run_id, event, False
        self.statements: list[tuple[str, tuple[Any, ...]]] = []

    def transaction(self) -> Any:
        conn = self

        class Savepoint:
            def __enter__(self) -> None:
                return None

            def __exit__(self, kind: Any, *_: Any) -> None:
                conn.rolled_back = kind is not None

        return Savepoint()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        self.statements.append((sql, params))
        row: dict[str, Any] | None = (
            {"id": self.run_id}
            if "FROM generation_runs" in sql
            else {"payload": self.event}
            if "FROM project_events" in sql and self.event
            else None
        )
        return SimpleNamespace(fetchone=lambda: row)


def test_a_composition_build_failure_keeps_the_finished_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 2026-11-21: building the final video raised inside complete-render, which rolled
    # back the last finished chunk and showed that scene as "Couldn't render".
    from menumotion_api import production

    def broken(*_: Any) -> None:
        raise ValueError("List should have at most 5401 items")

    monkeypatch.setattr(production, "advance_production", broken)
    run_id = str(uuid4())
    conn = EventConn(run_id)
    assert production.advance_or_record(conn, cast(Any, None), uuid4()) is False
    assert conn.rolled_back
    event = conn.statements[-1]
    assert "composition_build_failed" in event[0]
    assert event[1][1].obj == {"run_id": run_id, "message": production.COMPOSITION_BUILD_FAILED}


def test_a_recorded_build_failure_shows_as_a_failed_final_video() -> None:
    from menumotion_api import production

    message = {"run_id": "r", "message": production.COMPOSITION_BUILD_FAILED}
    running = {"id": "r", "status": "running", "composition_hash": None}
    assert production.build_failure(EventConn("r", message), uuid4(), running) == {
        "id": None,
        "status": "failed",
        "error": production.COMPOSITION_BUILD_FAILED,
    }
    # Once a composition exists (or the run ended) its own job status applies.
    assert (
        production.build_failure(
            EventConn("r", message), uuid4(), {**running, "composition_hash": "sha256:x"}
        )
        is None
    )
    assert production.build_failure(EventConn("r"), uuid4(), running) is None
