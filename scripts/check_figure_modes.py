"""Offline sandbox samples proving original figures stay still and guided images move."""

import json
import tempfile
import threading
from pathlib import Path

from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk, RenderResult
from menumotion_agent.ingest_runner import run_ingest
from PIL import Image, ImageDraw

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing


def main() -> None:
    destination = Path(".cache/figure-workflow")
    destination.mkdir(parents=True, exist_ok=True)
    source = Image.new("RGB", (800, 400), "white")
    draw = ImageDraw.Draw(source)
    draw.rectangle((25, 55, 375, 340), outline="navy", width=5)
    draw.line((45, 300, 130, 240, 230, 260, 350, 100), fill="teal", width=8)
    draw.rectangle((425, 55, 775, 340), outline="darkred", width=5)
    draw.ellipse((500, 100, 700, 300), fill="orange")
    draw.text((30, 20), "Synthetic source: panel A", fill="black")
    draw.text((430, 20), "Panel B: illustration", fill="black")
    draw.text(
        (30, 370), "Synthetic scale and labels must remain in the complete original", fill="black"
    )
    original = destination / "source.png"
    source.save(original)
    raw = original.read_bytes()
    adapter = ManimAdapter()
    results = []
    for motion in ("none", "guided"):
        spec = RenderSpec(
            adapter="manim",
            adapter_version=adapter.version,
            template="figure_callout@1",
            params={"figure_id": "synthetic-source", "motion": motion},
            inputs=[ArtifactRef(name="figure", sha256=digest(raw))],
            timing=Timing(fps=15, frames=150),
            quality="preview",
            resolution=[640, 360],
            alpha=False,
            seed=42,
        )
        hashes = []
        for at in (0, 75, 149):
            print(f"Rendering {motion} frame {at}", flush=True)
            with tempfile.TemporaryDirectory(prefix="menumotion-figure-modes-") as temporary:
                root = Path(temporary)
                inputs, output = root / "input", root / "output"
                inputs.mkdir()
                output.mkdir()
                (inputs / "figure").write_bytes(raw)
                (inputs / "request.json").write_text(
                    Chunk(spec=spec, start_frame=at, end_frame=at + 1).model_dump_json()
                )
                result = run_ingest(
                    inputs,
                    output,
                    lambda: None,
                    threading.Event(),
                    image="menumotion-manim:local",
                    timeout_seconds=180,
                    memory="2g",
                )
                if result.get("status") != "accepted":
                    raise RuntimeError(f"Figure sample rejected: {result}")
                entry = next(f for f in result["files"] if f["path"] == "render-report.json")
                report = RenderResult.model_validate_json(
                    (output / "files" / entry["sha256"][7:]).read_bytes()
                )
                if any(not check.passed for check in adapter.verify(report, spec)):
                    raise RuntimeError("Figure sample failed verification")
                frame = report.files[0]
                data = (output / "files" / frame.sha256[7:]).read_bytes()
                if digest(data) != frame.sha256:
                    raise RuntimeError("Figure sample checksum differs")
                (destination / f"{motion}-{at:03}.png").write_bytes(data)
                hashes.append(frame.sha256)
        if (motion == "none" and len(set(hashes)) != 1) or (
            motion == "guided" and len(set(hashes)) != 3
        ):
            raise RuntimeError(f"Unexpected image movement in {motion} mode")
        results.append(
            {"spec": spec.model_dump(mode="json"), "sample_frames": [0, 75, 149], "hashes": hashes}
        )
    sheet = Image.new("RGB", (1920, 720), "white")
    for row, mode in enumerate(("none", "guided")):
        for column, at in enumerate((0, 75, 149)):
            with Image.open(destination / f"{mode}-{at:03}.png") as sample_image:
                sheet.paste(sample_image, (column * 640, row * 360))
    sheet.save(destination / "contact-sheet.png")
    (destination / "report.json").write_text(
        json.dumps({"model_calls": False, "samples": results}, indent=2) + "\n"
    )
    print(
        "PASS: static frames identical; guided reveal/zoom/whole-image return differ. "
        f"Samples: {destination}"
    )


if __name__ == "__main__":
    main()
