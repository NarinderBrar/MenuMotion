"""Report existing Phase 1 artifacts; never generates code or calls a model.

The manifest is the spike's --set JSON with a required cohort per entry:
reference, development or held_out. Paths are relative to the manifest. Each entry
has id, paper_id, figure, cohort, and optional metrics and baseline paths. Metrics
default to ROOT/ID/metrics.json. Optional owner reviews use id, decision
(approved/rejected), tested_in_studio (boolean), and notes.
"""

import argparse
import json
import math
from pathlib import Path
from typing import Any

MEASUREMENTS = ("attempts", "input_tokens", "output_tokens", "generate_s", "render_s")
COHORTS = ("reference", "development", "held_out")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text())


def collect(manifest: Path, root: Path, reviews: Path | None = None) -> dict[str, Any]:
    entries = load_json(manifest)
    if not isinstance(entries, list) or not entries:
        raise ValueError("Manifest must contain a nonempty list of scenes")
    review_rows = load_json(reviews) if reviews else []
    if not isinstance(review_rows, list):
        raise ValueError("Reviews must be a list")
    by_id: dict[str, Any] = {}
    for review in review_rows:
        scene_id = review["id"]
        if scene_id in by_id:
            raise ValueError(f"Duplicate review: {scene_id}")
        if review.get("decision") not in ("approved", "rejected"):
            raise ValueError(f"Invalid review decision: {scene_id}")
        by_id[scene_id] = review
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    papers: dict[str, str] = {}
    for entry in entries:
        scene_id = entry["id"]
        if scene_id in seen:
            raise ValueError(f"Duplicate scene: {scene_id}")
        seen.add(scene_id)
        cohort = entry["cohort"]
        if cohort not in COHORTS:
            raise ValueError(f"Unknown cohort: {cohort}")
        paper = entry["paper_id"]
        if not paper or not entry.get("figure"):
            raise ValueError(f"Paper and figure are required: {scene_id}")
        if paper in papers and papers[paper] != cohort:
            raise ValueError(f"Paper occurs in different cohorts: {paper}")
        papers[paper] = cohort
        metrics_path = (
            manifest.parent / entry["metrics"]
            if entry.get("metrics")
            else root / scene_id / "metrics.json"
        )
        metrics = load_json(metrics_path) if metrics_path.is_file() else {}
        values: dict[str, int | float | None] = {}
        for key in MEASUREMENTS:
            value = metrics.get(key)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
                or (key in ("attempts", "input_tokens", "output_tokens") and int(value) != value)
            ):
                raise ValueError(f"Invalid {key}: {scene_id}")
            values[key] = value
        baseline = manifest.parent / entry["baseline"] if entry.get("baseline") else None
        video = metrics_path.parent / "scene.mp4"
        review = by_id.get(scene_id, {})
        rendered = metrics.get("status") == "rendered" and video.is_file()
        compared = baseline is not None and baseline.is_file() and rendered
        approved = (
            compared
            and review.get("decision") == "approved"
            and review.get("tested_in_studio") is True
        )
        rows.append(
            {
                "id": scene_id,
                "paper_id": paper,
                "figure": entry["figure"],
                "cohort": cohort,
                "status": metrics.get("status", "missing"),
                **values,
                "metrics_path": str(metrics_path.resolve()),
                "generated_video": str(video.resolve()) if video.is_file() else None,
                "baseline_video": str(baseline.resolve())
                if baseline and baseline.is_file()
                else None,
                "rendered": rendered,
                "compared": compared,
                "owner_approved_in_studio": approved,
                "review": review or None,
                "errors": metrics.get("errors", []),
            }
        )
    if unknown := set(by_id) - seen:
        raise ValueError(f"Reviews not in manifest: {sorted(unknown)}")
    cohorts: dict[str, Any] = {}
    for cohort in COHORTS:
        selected = [row for row in rows if row["cohort"] == cohort]
        rendered_rows = [row for row in selected if row["rendered"]]
        repair_rows = [row for row in selected if (row["attempts"] or 0) > 1]
        repaired = sum(row["rendered"] for row in repair_rows)
        cohorts[cohort] = {
            "scenes": len(selected),
            "papers": len({row["paper_id"] for row in selected}),
            "rendered": len(rendered_rows),
            "success_rate": len(rendered_rows) / len(selected) if selected else None,
            "repair_scenes": len(repair_rows),
            "repaired": repaired,
            "repair_success_rate": repaired / len(repair_rows) if repair_rows else None,
            "approved": sum(row["owner_approved_in_studio"] for row in selected),
            "measurements": {
                key: {
                    "recorded_total": sum(row[key] for row in selected if row[key] is not None),
                    "missing_scenes": [row["id"] for row in selected if row[key] is None],
                }
                for key in MEASUREMENTS
            },
        }
    pending = []
    for cohort in ("development", "held_out"):
        stats = cohorts[cohort]
        if stats["scenes"] == 0 or stats["approved"] != stats["scenes"]:
            pending.append(f"{cohort}: owner Studio comparisons incomplete")
        if any(m["missing_scenes"] for m in stats["measurements"].values()):
            pending.append(f"{cohort}: measurements incomplete")
        rate = stats["repair_success_rate"]
        if rate is None:
            pending.append(f"{cohort}: repair success unmeasured (no repair cases)")
        elif rate < 0.8:
            pending.append(f"{cohort}: repair success below 80%")
    if cohorts["held_out"]["papers"] < 5:
        pending.append("held_out: fewer than five distinct papers")
    return {"scenes": rows, "cohorts": cohorts, "pending": pending}


def markdown(report: dict[str, Any]) -> str:
    def cell(value: Any) -> str:
        return str(value if value is not None else "unknown").replace("|", "\\|").replace("\n", " ")

    lines = [
        "# Generated Manim Phase 1 measurements",
        "",
        "Existing artifacts only. Render success is not a scientific or visual quality verdict.",
        "Reference papers are reported separately. Missing measurements are unknown, not zero.",
        "Approval requires paired videos and an explicit owner review in Studio.",
        "",
        "| Scene | Cohort | Status | Attempts | Input tokens | Output tokens | "
        "Generate s | Render s | Owner approved in Studio |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in report["scenes"]:
        values = [row["id"], row["cohort"], row["status"]]
        values.extend(row[key] for key in MEASUREMENTS)
        values.append(row["owner_approved_in_studio"])
        lines.append("| " + " | ".join(cell(v) for v in values) + " |")
    lines.extend(["", "## Rates", ""])
    for cohort, stats in report["cohorts"].items():
        rate = stats["repair_success_rate"]
        repair = f"{rate:.1%}" if rate is not None else "unmeasured"
        lines.append(
            f"- {cohort}: {stats['rendered']}/{stats['scenes']} scenes rendered across "
            f"{stats['papers']} papers; repair success {stats['repaired']}/"
            f"{stats['repair_scenes']} ({repair}); owner approvals {stats['approved']}."
        )
    lines.extend(["", "## Pending evidence", ""])
    lines.extend(f"- {item}" for item in report["pending"])
    if not report["pending"]:
        lines.append(
            "Recorded checks satisfied; the owner still makes the final go/no-go decision."
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = collect(args.manifest, args.root, args.reviews)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "report.md").write_text(markdown(report))
    print(args.out / "report.md")


if __name__ == "__main__":
    main()
