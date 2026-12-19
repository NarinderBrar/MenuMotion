"""Verify the real-paper TIFF contract and its bounded production binding without jobs."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path

from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.native_microscopy import (
    TEMPLATE,
    MicroscopyBinding,
    binding_params,
    validate_plan,
)
from menumotion_agent.adapters.scientific_image_inputs import DisplayWindow, preview, sha256
from PIL import Image

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(".cache/phase-d/microscopy"))
    args = parser.parse_args()
    benchmark = json.loads(args.benchmark.read_text())
    raw = args.source.read_bytes()
    if hashlib.md5(raw, usedforsecurity=False).hexdigest() != benchmark["repository_md5"]:
        raise ValueError("Source bytes differ from the repository checksum")
    paper = Path(os.path.expandvars(benchmark["paper_pdf"])).expanduser()
    if sha256(paper.read_bytes()) != benchmark["paper_sha256"]:
        raise ValueError("Benchmark paper differs from its frozen source")
    png, report = preview(raw, benchmark["source_sha256"], DisplayWindow(**benchmark["window"]))
    for measured, expected in (
        ("source_dimensions", "expected_dimensions"),
        ("native_value_range", "expected_native_range"),
        ("clipped_below", "expected_clipped_below"),
        ("clipped_above", "expected_clipped_above"),
    ):
        if report[measured] != benchmark[expected]:
            raise ValueError(f"Benchmark differs at {measured}")
    # Independently recompute every displayed value from the original source,
    # including endpoint/clipping behavior. No digitization or source adjustment.
    with Image.open(io.BytesIO(raw)) as source, Image.open(io.BytesIO(png)) as display:
        low, high = benchmark["window"]["low"], benchmark["window"]["high"]
        error = 0
        for y in range(source.height):
            for x in range(source.width):
                value = source.getpixel((x, y))
                assert isinstance(value, int)
                expected = max(0, min(255, int((value - low) * 255 / (high - low) + 0.5)))
                actual = display.getpixel((x, y))
                assert isinstance(actual, int)
                error = max(error, abs(actual - expected))
        if error:
            raise ValueError("Displayed pixels differ from declared intensity mapping")
    if sha256(args.source.read_bytes()) != benchmark["source_sha256"]:
        raise ValueError("The native source changed")

    params = binding_params(
        figure_id=benchmark["figure_id"],
        report=report,
        paper_sha256=benchmark["paper_sha256"],
        repository_file_id=benchmark["repository_file_id"],
        repository_md5=benchmark["repository_md5"],
        dataset_doi=benchmark["dataset_doi"],
        dataset_version=benchmark["dataset_version"],
        source_label=benchmark["source_label"],
        focus=benchmark["guided_focus"],
    )
    plan = MicroscopyBinding.model_validate(params)
    preflight = RenderSpec(
        adapter="manim",
        adapter_version="preflight",
        template=TEMPLATE,
        params=params,
        inputs=[ArtifactRef(name="source", sha256=report["source_sha256"])],
        quality="still",
        resolution=list(tier_settings("still").resolution),
        timing=Timing(fps=tier_settings("still").fps, frames=1),
        alpha=False,
        seed=42,
    )
    narration = f"Here is {benchmark['guided_focus']['narration_anchor']} in the raw source."
    errors = validate_plan(preflight, narration)
    if errors:
        raise ValueError("Production binding failed preflight: " + "; ".join(errors))
    if not validate_plan(preflight, "A different narration."):
        raise ValueError("Production binding accepted a missing narration anchor")

    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "display-preview.png").write_bytes(png)
    report.update(
        paper_sha256=benchmark["paper_sha256"],
        source_url=benchmark["source_url"],
        dataset_doi=benchmark["dataset_doi"],
        dataset_version=benchmark["dataset_version"],
        repository_checksum_verified=True,
        all_display_pixels_verified=True,
        maximum_display_error=error,
        figure_id=benchmark["figure_id"],
        figure_mapping=benchmark["figure_mapping"],
        workbook_sheet=benchmark["workbook_sheet"],
        workbook_row=benchmark["workbook_row"],
        source_label=benchmark["source_label"],
        source_owner="project-private",
        production_template=TEMPLATE,
        production_binding_preflight="passed",
        production_actions=list(plan.actions),
        ending_state=plan.ending_state,
        author_acceptance="pending",
    )
    (args.output / "input-report.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.output / "production-binding.json").write_text(json.dumps(params, indent=2) + "\n")
    print(
        f"PASS: {report['pixel_count']} native uint16 pixels preserved; "
        f"all display pixels match; clipped below/above="
        f"{report['clipped_below']}/{report['clipped_above']}; "
        f"{TEMPLATE} binding preflight passed. Author acceptance pending."
    )


if __name__ == "__main__":
    main()
