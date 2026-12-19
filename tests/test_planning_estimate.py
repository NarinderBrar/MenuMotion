"""Timing is approximate; completion is driven only by observed work."""

from datetime import UTC, datetime, timedelta

from menumotion_api.planning_estimate import summarize

NOW = datetime(2026, 11, 14, 12, tzinfo=UTC)
VIDEO_ONLY = {"video": True, "lab": False, "page": False}


def test_evidence_uses_batch_counts_and_waits_for_total_before_estimating() -> None:
    before = summarize(
        {"status": "running", "message": "Reading paper evidence"}, VIDEO_ONLY, {}, NOW
    )
    assert before["percentage"] == 0 and before["remaining_seconds"] is None
    progress = summarize(
        {"status": "running", "message": "Reviewed evidence batch 5 of 10", "updated_at": NOW},
        VIDEO_ONLY,
        {"evidence": [20, 30, 25]},
        NOW,
    )
    assert progress["percentage"] == 20
    assert progress["remaining_seconds"] == 125 + 30 + 180 + 20 + 5
    assert progress["basis"] == "recent_runs"


def test_scene_eta_uses_median_and_elapsed_time_but_percentage_stays_fixed() -> None:
    stage = {"status": "running", "message": "Writing video scenes", "updated_at": NOW}
    first = summarize(stage, VIDEO_ONLY, {"scenes": [100, 120, 500]}, NOW)
    later = summarize(stage, VIDEO_ONLY, {"scenes": [100, 120, 500]}, NOW + timedelta(seconds=60))
    assert first["remaining_seconds"] == 145 and later["remaining_seconds"] == 85
    assert first["percentage"] == later["percentage"] == 47
    overtime = summarize(
        stage, VIDEO_ONLY, {"scenes": [100, 120, 500]}, NOW + timedelta(seconds=150)
    )
    assert overtime["over_estimate"] and overtime["remaining_seconds"] is None
    assert overtime["percentage"] == 47


def test_figure_inspection_failure_keeps_completed_evidence_progress() -> None:
    result = summarize(
        {"status": "not_started", "failure": {"stage": "figure_analysis"}}, VIDEO_ONLY, {}, NOW
    )
    assert result["percentage"] == 41 and result["remaining_seconds"] is None


def test_detailed_scene_eta_counts_remaining_independent_scene_calls() -> None:
    stage = {"status": "running", "message": "Writing video scene 3 of 8", "updated_at": NOW}
    result = summarize(
        stage, VIDEO_ONLY, {"scene_detail": [30, 50, 40]}, NOW + timedelta(seconds=10)
    )
    assert result["percentage"] == 59
    assert result["remaining_seconds"] == 6 * 40 - 10 + 25
    overtime = summarize(stage, VIDEO_ONLY, {"scene_detail": [40]}, NOW + timedelta(seconds=50))
    assert overtime["over_estimate"] and overtime["remaining_seconds"] is None


def test_output_choices_control_remaining_work_and_initial_estimates_are_labelled() -> None:
    stage = {"status": "running", "message": "Writing video scenes", "updated_at": NOW}
    video = summarize(stage, VIDEO_ONLY, {}, NOW)
    all_outputs = summarize(stage, {"video": True, "lab": True, "page": True}, {}, NOW)
    assert video["remaining_seconds"] == 205
    assert all_outputs["remaining_seconds"] == 355
    assert video["basis"] == "initial_estimate"
    assert video["percentage"] > all_outputs["percentage"]


def test_only_saved_draft_is_complete_and_stopped_or_queued_work_has_no_countdown() -> None:
    saving = summarize(
        {"status": "running", "message": "Saving storyboard draft"}, VIDEO_ONLY, {}, NOW
    )
    assert saving["percentage"] == 98
    done = summarize({"status": "succeeded"}, VIDEO_ONLY, {}, NOW)
    assert done["percentage"] == 100 and done["remaining_seconds"] == 0
    stopped = summarize(
        {"status": "not_started", "failure": {"stage": "scenes"}}, VIDEO_ONLY, {}, NOW
    )
    assert stopped["percentage"] == 47 and stopped["remaining_seconds"] is None
    queued = summarize({"status": "queued"}, VIDEO_ONLY, {}, NOW)
    assert queued["percentage"] == 0 and queued["remaining_seconds"] is None


def test_finishing_evidence_batches_is_not_the_end_of_the_storyboard() -> None:
    progress = summarize(
        {"status": "running", "message": "Reviewed evidence batch 10 of 10", "updated_at": NOW},
        VIDEO_ONLY,
        {},
        NOW + timedelta(seconds=5),
    )
    assert progress["percentage"] == 41
    assert not progress["over_estimate"] and progress["remaining_seconds"] == 235
