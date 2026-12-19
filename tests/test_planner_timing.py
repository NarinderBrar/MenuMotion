"""Duration conflicts and unusable timelines stop before generation calls."""

from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api.intake_rules import Corrections, evaluate
from menumotion_api.planner import service
from menumotion_api.planner.contracts import PlanProposal, ProposedPage, ProposedSection
from menumotion_api.planner.instructions import parse_instructions
from menumotion_api.planner.timing import rebalance, timing_problems, total_duration_requests
from menumotion_api.projects import ProjectConflict
from test_custom_storyboard import shot
from test_generated_video import document, store
from test_intake import clean_sources

from menumotion_specs.models import EvidencePack, ResearchBrief


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Create a 160-second cinematic scientific video.", (160,)),
        ("Video duration: 2.5 minutes.", (150,)),
        ("The video should last 120 seconds.", (120,)),
        ("Total duration is 90 seconds.", (90,)),
        ("Target video: 125 s.", (125,)),
        ("Target: 1:30, 16:9 aspect.", (90,)),
        ("Show motion measured over 160 seconds in the experiment.", ()),
        ("Scene 1: a 10-second animation.\nScene 2: 20 seconds.", ()),
        ("0:10 Hook\n0:20 Results", ()),
        ("English, 16:9 aspect", ()),
        ("Do not create a 60-second video. Create a 160-second video.", (160,)),
        ("Create a 120–160 second video.", ()),
        ("Create at least a 120-second video.", ()),
        ("Create a 160-second video. Total duration: 60 seconds.", (160, 60)),
    ],
)
def test_total_duration_requests_are_separate_from_scientific_times(
    text: str, expected: tuple[int, ...]
) -> None:
    assert total_duration_requests(text) == expected


def test_conflict_blocks_intake_until_prompt_and_selected_total_agree() -> None:
    items = clean_sources()
    corrections = Corrections(
        video="Create a 160-second cinematic scientific video.", duration_s=60
    )
    result = evaluate(items, corrections, {"duration_seconds": 60})
    assert not result["ready"]
    conflict = next(i for i in result["issues"] if i["code"] == "duration_conflict")
    assert conflict["blocking"] and conflict["field"] == "video"
    assert "60 s" in conflict["message"] and "160 s" in conflict["message"]
    assert result["video"]["target_duration_s"] == 60
    assert result["instructions"]["video"] == corrections.video
    agreed = corrections.model_copy(update={"video": "Create a 60-second cinematic video."})
    assert evaluate(items, agreed, {"duration_seconds": 60})["ready"]
    changed_total = corrections.model_copy(
        update={"duration_s": 165, "video": "Create a 165-second video."}
    )
    assert evaluate(items, changed_total, {"duration_seconds": 165})["ready"]


def test_preferences_do_not_silently_yield_to_an_uploaded_duration() -> None:
    result = evaluate(clean_sources(), Corrections(), {"duration_seconds": 60})
    assert result["video"]["target_duration_s"] == 60
    assert any(i["code"] == "duration_conflict" for i in result["issues"])


def test_multiple_totals_conflict_even_if_one_matches_and_no_video_skips_conflict() -> None:
    report = parse_instructions(
        "",
        frozen={"video": "Create a 60-second video. Total duration: 160 seconds."},
        target_seconds=60,
        outputs={"video": True, "lab": False},
    )
    assert any(i.code == "duration_conflict" and i.severity == "error" for i in report.issues)
    no_video = parse_instructions(
        "",
        frozen={"video": report.video_text},
        target_seconds=60,
        outputs={"video": False, "lab": False},
    )
    assert not any(i.code == "duration_conflict" for i in no_video.issues)


@pytest.mark.parametrize(
    ("duration", "fails"), [(114, False), (126, False), (113.99, True), (126.01, True)]
)
def test_planned_duration_tolerance_is_inclusive(duration: float, fails: bool) -> None:
    assert bool(timing_problems([shot(duration_s=duration).proposed()], 120)) is fails


def test_custom_shot_narration_must_fit_its_interval() -> None:
    assert not timing_problems([shot(duration_s=60, narration="word " * 156).proposed()], 60)
    assert (
        "narration"
        in timing_problems([shot(duration_s=60, narration="word " * 157).proposed()], 60)[0]
    )


@pytest.mark.parametrize("failure", ["conflict", "timeline", "speech"])
def test_service_timing_preflight_precedes_expensive_work(
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    data: dict[str, Any] = {
        "pack": EvidencePack(items=[]),
        "brief": ResearchBrief(
            problem="Synthetic", method="Synthetic", findings=[], limitations=[]
        ),
        "instructions": "Synthetic",
        "sources": [],
        "bundle": {"content_hash": "synthetic"},
        "synthetic": True,
        "intake_report": {
            "instructions": {
                "video": "Create a 160-second video."
                if failure == "conflict"
                else "Create a 60-second video."
            },
            "video": {"target_duration_s": 60},
            "outputs": {"video": True, "lab": False, "page": False},
            "production_style": "detailed",
        },
    }
    monkeypatch.setattr(service, "planning_inputs", lambda *args: data)
    monkeypatch.setattr(service, "frozen_rows", lambda *args: None)
    proposed = shot(
        duration_s=10 if failure == "timeline" else 60,
        # Far beyond any tolerance; a small overrun is rebalanced instead (see below).
        narration="word " * 200 if failure == "speech" else "Synthetic",
    ).proposed()
    plan = PlanProposal(
        scenes=[proposed],
        lab=None,
        page=ProposedPage(
            title="Synthetic", sections=[ProposedSection(kind="video", title="Synthetic")]
        ),
    )
    planner = MagicMock(return_value=(plan, {}, []))
    monkeypatch.setattr(service, "combined_proposal", planner)
    repair = MagicMock()
    monkeypatch.setattr(service, "repair_scenes", repair)
    generate = MagicMock()
    monkeypatch.setattr("menumotion_api.planner.generated_video.generate_video", generate)
    gateway = MagicMock()
    with pytest.raises(ProjectConflict, match="duration|Planned scenes|narration"):
        service.plan_project(uuid4(), uuid4(), uuid4(), MagicMock(), gateway, "synthetic-timing")
    assert planner.call_count == (0 if failure == "conflict" else 1)
    gateway.run.assert_not_called()
    repair.assert_not_called()
    generate.assert_not_called()


@pytest.mark.parametrize("failure", ["conflict", "timeline", "speech"])
def test_scoped_regeneration_checks_saved_duration_before_any_call(failure: str) -> None:
    from menumotion_api.planner.generated_video import regenerate_scene

    doc = document()
    if failure == "speech":
        doc["storyboard"]["scenes"][0]["narration"].update(end=60, text="word " * 157)
    original = deepcopy(doc)
    fake = store()
    conn = fake.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = {
        "report": {
            "video": {"target_duration_s": 60},
            "instructions": {
                "video": "Create a 160-second video."
                if failure == "conflict"
                else "Create a 60-second video."
            },
        }
    }
    receipt = conn.execute.return_value
    conn.execute.side_effect = lambda query, *args: (
        MagicMock(fetchone=MagicMock(return_value=None)) if "FROM ai_voices" in query else receipt
    )
    gateway = MagicMock()
    with pytest.raises(ProjectConflict, match="duration|Planned scenes|narration"):
        regenerate_scene(
            doc,
            doc["storyboard"]["scenes"][0]["id"],
            "Cinematic 3D",
            store=fake,
            project=uuid4(),
            owner=uuid4(),
            gateway=gateway,
            key="synthetic",
        )
    gateway.run.assert_not_called()
    fake.put_artifact.assert_not_called()
    assert doc == original


def test_slightly_fast_scene_borrows_time_without_changing_words_or_total() -> None:
    # The 2026-11-26 failure: 19 words in 7 s (2.71 words/s) discarded a whole plan.
    scenes = [
        shot(1, duration_s=8, narration="Short line."),
        shot(2, duration_s=45, narration="word " * 60),
        shot(3, duration_s=7, narration="word " * 19),
    ]
    proposed = [s.proposed() for s in scenes]
    adjusted, notes = rebalance(proposed, 60)
    assert timing_problems(proposed, 60) and not timing_problems(adjusted, 60)
    assert [s.narration for s in adjusted] == [s.narration for s in proposed]
    assert sum(s.duration_s for s in adjusted) == pytest.approx(60.4)  # Within ±3 s.
    assert adjusted[2].duration_s == pytest.approx(7.4)
    assert "s3 +0.4 s" in notes[0]


def test_rebalance_takes_from_spare_scenes_when_total_has_no_room() -> None:
    proposed = [
        shot(1, duration_s=30, narration="word " * 10).proposed(),
        shot(2, duration_s=33, narration="word " * 95).proposed(),  # Needs 36.6 s.
    ]
    adjusted, notes = rebalance(proposed, 60)  # Total already at 63 = 60 + tolerance.
    assert not timing_problems(adjusted, 60)
    assert sum(s.duration_s for s in adjusted) == pytest.approx(63)
    assert adjusted[0].duration_s == pytest.approx(26.4) and "s1 −3.6 s" in notes[0]


def test_rebalance_never_starves_a_scene_and_leaves_impossible_plans_unchanged() -> None:
    proposed = [
        shot(1, duration_s=2, narration="Hi.").proposed(),  # Already at the minimum.
        shot(2, duration_s=58, narration="word " * 200).proposed(),
    ]
    adjusted, notes = rebalance(proposed, 60)
    assert adjusted == proposed and notes == []
    assert timing_problems(adjusted, 60)
    assert rebalance([shot(1, duration_s=60).proposed()], 60) == (
        [shot(1, duration_s=60).proposed()],
        [],
    )
