from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from menumotion_api.llm.attribution import attribute, purpose

T0 = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def call(
    request_id: str | None,
    prompt_version: str,
    tokens_in: int,
    tokens_out: int = 0,
    *,
    stage: str = "combined_plan",
    status: str = "succeeded",
    minute: int = 0,
    simulated: bool = False,
    provider: str = "claude_code",
    confirmed: bool = True,
    cache_read: int = 0,
) -> dict[str, Any]:
    return {
        "request_id": request_id,
        "stage": stage,
        "prompt_version": prompt_version,
        "provider": provider,
        "status": status,
        "is_simulated": simulated,
        "usage_confirmed": confirmed,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cache_read_input_tokens": cache_read,
        "created_at": T0 + timedelta(minutes=minute),
    }


def scene(scene_id: str, adapter: str, route: str, request_ids: list[str]) -> dict[str, Any]:
    return {
        "id": scene_id,
        "title": scene_id.upper(),
        "generation": {
            "adapter": adapter,
            "route": route,
            "attempts": 1,
            "request_ids": request_ids,
        },
    }


@pytest.mark.parametrize(
    ("stage", "version", "expected"),
    [
        ("combined_plan", "generated-blender-v7-label-layout", "blender_generation"),
        ("combined_plan", "generated-manim-v6-label-layout", "manim_generation"),
        ("combined_plan", "generated-visual-qa-v3-repair-review", "visual_qa"),
        ("visual_qa", "generated-blender-qa-v1", "visual_qa"),
        ("combined_plan", "generated-inventory-v1", "figure_inventory"),
        ("combined_plan", "custom-storyboard-v2-author-treatment", "planning"),
        ("evidence_pack", "evidence-published-v2", "evidence"),
        ("lab_spec", "unknown-prompt-v1", "lab_spec"),
    ],
)
def test_purpose_separates_work_sharing_one_routing_stage(
    stage: str, version: str, expected: str
) -> None:
    assert purpose(stage, version) == expected


def test_baseline_shape_counts_rejected_failed_and_shared_work_once() -> None:
    calls = [
        call("ev1", "evidence-published-v2", 100, 10, stage="evidence_pack"),
        call("ev2", "evidence-published-v2", 100, 10, stage="evidence_pack"),
        call("plan", "custom-storyboard-v2-author-treatment", 300, 30, minute=5),
        call("style", "generated-style-v2-fixed-palette", 40, 4, minute=6),
        call("inv", "generated-inventory-v1", 60, 6, minute=6),
        # Blender scene: one provider attempt failed invalid_output, retry succeeded,
        # and the returned code was then rejected statically.
        call("b1", "generated-blender-v7", 500, 50, status="invalid_output", minute=7),
        call("b1", "generated-blender-v7", 400, 40, minute=8),
        call("m1", "generated-manim-v6", 200, 20, minute=9),
        call("qa1", "generated-visual-qa-v3", 70, 7, minute=10),
        call(None, "gateway-check-v1", 999, 1, simulated=True, provider="fixture"),
    ]
    scenes = [
        scene("s01", "blender_code", "fallback", ["style", "inv", "b1"]),
        scene("s02", "manim_code", "generated", ["style", "inv", "m1", "qa1"]),
    ]
    outcomes: dict[str, dict[str, Any]] = {
        "s01": {"status": "not_generated", "label": "Requested animation unavailable"},
        "s02": {"status": "needs_review", "label": "Generated", "selected_candidate": 1},
    }

    result = attribute(calls, scenes, outcomes)

    by_purpose = {row["purpose"]: row for row in result["purposes"]}
    assert by_purpose["blender_generation"]["calls"] == 2
    assert by_purpose["blender_generation"]["failed"] == 1
    assert by_purpose["blender_generation"]["total_tokens"] == 990
    assert by_purpose["evidence"]["calls"] == 2
    assert "gateway-check-v1" not in by_purpose and "gateway_check" not in by_purpose
    assert sum(row["total_tokens"] for row in result["purposes"]) == sum(
        c["tokens_in"] + c["tokens_out"] for c in calls if not c["is_simulated"]
    )

    s01, s02 = result["scenes"]
    assert (s01["code_tokens"], s01["provider_failed_tokens"], s01["usable"]) == (990, 550, False)
    assert (s02["code_tokens"], s02["own_tokens"], s02["usable"]) == (220, 297, True)
    assert result["shared_scene_tokens"] == 44 + 66
    assert result["unlinked_tokens"] == 220 + 330  # Evidence and planning stay project-level.
    assert result["generation"] == {
        "scenes": 2,
        "usable_scenes": 1,
        "code_tokens": 1210,
        "rejected_tokens": 990,
        "provider_failed_tokens": 550,
        "tokens_per_usable_scene": 1210,
    }
    latest = result["latest_run"]
    assert latest["calls"] == 7 and latest["since"] == (T0 + timedelta(minutes=5)).isoformat()


def test_no_usable_scene_reports_unavailable_not_zero() -> None:
    calls = [call("b1", "generated-blender-v7", 400, 40)]
    result = attribute(
        calls,
        [scene("s01", "blender_code", "fallback", ["b1"])],
        {"s01": {"status": "missing"}},
    )
    assert result["generation"]["tokens_per_usable_scene"] is None
    assert result["generation"]["rejected_tokens"] == 440
    assert result["latest_run"] is None  # No planning call: no run boundary is invented.


def test_unknown_usage_and_stale_selection_are_not_counted_as_usable() -> None:
    calls = [call("m1", "generated-manim-v6", 0, 0, confirmed=False, status="provider_error")]
    result = attribute(
        calls,
        [scene("s01", "manim_code", "generated", ["m1"])],
        {"s01": {"status": "needs_review", "selected_candidate": None}},
    )
    assert result["purposes"][0]["unknown_usage"] == 1
    assert result["generation"]["usable_scenes"] == 0


def test_history_without_a_storyboard_stays_unlinked() -> None:
    calls = [call("b1", "generated-blender-v7", 400, 40)]
    result = attribute(calls, [], {})
    assert result["scenes"] == [] and result["unlinked_tokens"] == 440
    assert result["generation"]["code_tokens"] == 0


def test_prompt_drift_flags_only_stale_calls_after_api_start() -> None:
    from menumotion_api.llm.versions import prompt_drift, prompt_versions

    loaded = prompt_versions()["blender_generation"]
    calls = [
        # Before this API started: history, not drift.
        call("old", "generated-blender-v5-inline-rules", 1, minute=0),
        call("new", loaded, 1, minute=20),
        # After start with an older prompt: the host dispatcher has stale code.
        call("stale", "generated-blender-v6-supported-syntax", 1, minute=30),
        # Planning prompts differ between Basic and Detailed; never reported as drift.
        call("plan", "combined-plan-v1", 1, minute=30),
    ]
    drift = prompt_drift(calls, T0 + timedelta(minutes=10))
    assert drift == [
        {
            "purpose": "blender_generation",
            "recorded": "generated-blender-v6-supported-syntax",
            "loaded": loaded,
            "at": (T0 + timedelta(minutes=30)).isoformat(),
        }
    ]
    assert prompt_drift(calls[:2], T0 + timedelta(minutes=10)) == []


def test_runtime_report_names_loaded_prompts_and_adapter_fingerprints() -> None:
    from menumotion_api.llm.versions import runtime_report

    report = runtime_report()
    assert report["prompts"]["blender_generation"].startswith("generated-blender-v")
    assert report["adapters"]["blender_code"].startswith("blender-code-")
    assert report["adapters"]["composition"].startswith("sha256:")
