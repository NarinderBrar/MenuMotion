"""Phase 1 accounting must not turn partial runs into a passing evaluation."""

import json
from pathlib import Path
from typing import Any

import pytest
from scripts.report_generated_manim import collect, markdown


def write_json(path: Path, value: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return path


def scene(scene_id: str, cohort: str = "development") -> dict[str, str]:
    return {"id": scene_id, "paper_id": scene_id, "figure": "Fig 1", "cohort": cohort}


def record(root: Path, scene_id: str, attempts: int, status: str = "rendered") -> None:
    write_json(
        root / scene_id / "metrics.json",
        {
            "attempts": attempts,
            "status": status,
            "input_tokens": 100,
            "output_tokens": 50,
            "generate_s": 2.5,
            "render_s": 1.5,
        },
    )
    if status == "rendered":
        (root / scene_id / "scene.mp4").write_bytes(b"fixture")


def test_partial_run_keeps_missing_scenes_in_denominator(tmp_path: Path) -> None:
    manifest = write_json(tmp_path / "set.json", [scene("a"), scene("b"), scene("c")])
    record(tmp_path, "a", 1)
    record(tmp_path, "b", 4, "failed_after_repairs")
    report = collect(manifest, tmp_path)
    stats = report["cohorts"]["development"]
    assert stats["success_rate"] == 1 / 3
    assert stats["repair_success_rate"] == 0
    assert stats["measurements"]["input_tokens"] == {"recorded_total": 200, "missing_scenes": ["c"]}
    assert report["scenes"][2]["attempts"] is None
    assert "unknown" in markdown(report)


def test_first_try_success_is_not_a_repair_and_reference_is_separate(tmp_path: Path) -> None:
    manifest = write_json(tmp_path / "set.json", [scene("ref", "reference"), scene("dev")])
    record(tmp_path, "ref", 3)
    record(tmp_path, "dev", 1)
    report = collect(manifest, tmp_path)
    assert report["cohorts"]["reference"]["repair_success_rate"] == 1
    assert report["cohorts"]["development"]["repair_success_rate"] is None
    assert any("no repair cases" in item for item in report["pending"])


def test_claimed_render_without_video_is_not_success(tmp_path: Path) -> None:
    manifest = write_json(tmp_path / "set.json", [scene("a")])
    record(tmp_path, "a", 2)
    (tmp_path / "a" / "scene.mp4").unlink()
    assert collect(manifest, tmp_path)["cohorts"]["development"]["rendered"] == 0


def test_approval_needs_paired_artifacts_and_explicit_studio_review(tmp_path: Path) -> None:
    entry = {**scene("a"), "baseline": "basic.mp4"}
    manifest = write_json(tmp_path / "set.json", [entry])
    record(tmp_path, "a", 2)
    reviews = write_json(
        tmp_path / "reviews.json", [{"id": "a", "decision": "approved", "tested_in_studio": True}]
    )
    assert collect(manifest, tmp_path, reviews)["cohorts"]["development"]["approved"] == 0
    (tmp_path / "basic.mp4").write_bytes(b"fixture")
    assert collect(manifest, tmp_path, reviews)["cohorts"]["development"]["approved"] == 1
    write_json(reviews, [{"id": "a", "decision": "approved", "tested_in_studio": False}])
    assert collect(manifest, tmp_path, reviews)["cohorts"]["development"]["approved"] == 0


def test_cohorts_cannot_leak_and_multiple_figures_do_not_count_as_papers(tmp_path: Path) -> None:
    entries = [scene(f"figure-{i}", "held_out") for i in range(5)]
    for entry in entries:
        entry["paper_id"] = "one-paper"
    manifest = write_json(tmp_path / "set.json", entries)
    report = collect(manifest, tmp_path)
    assert report["cohorts"]["held_out"]["papers"] == 1
    assert any("five distinct papers" in item for item in report["pending"])
    entries.append({**scene("dev"), "paper_id": "one-paper"})
    write_json(manifest, entries)
    with pytest.raises(ValueError, match="different cohorts"):
        collect(manifest, tmp_path)


@pytest.mark.parametrize(
    "field,value",
    [("attempts", -1), ("attempts", 1.5), ("input_tokens", True), ("render_s", float("nan"))],
)
def test_invalid_measurements_are_rejected(tmp_path: Path, field: str, value: Any) -> None:
    manifest = write_json(tmp_path / "set.json", [scene("a")])
    write_json(tmp_path / "a" / "metrics.json", {field: value})
    with pytest.raises(ValueError, match=f"Invalid {field}"):
        collect(manifest, tmp_path)


def test_duplicate_scene_ids_are_rejected(tmp_path: Path) -> None:
    manifest = write_json(tmp_path / "set.json", [scene("a"), scene("a")])
    with pytest.raises(ValueError, match="Duplicate scene"):
        collect(manifest, tmp_path)
