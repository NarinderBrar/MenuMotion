"""Render deterministic benchmark samples in the production offline sandboxes.

No model calls or project mutations. Output is private local benchmark material.
Run after `make rebuild IMAGES="blender manim"`.
"""

import argparse
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sandbox import SANDBOX_IMAGES, get_adapter
from menumotion_agent.adapters.sdk import Chunk, RenderResult
from menumotion_agent.ingest_runner import run_ingest

from menumotion_specs.models import RenderSpec, Timing

KITS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "blender": (
        "blender",
        "hero_object_closeup@1",
        {
            "object": "tube_motor",
            "view": "cutaway",
            "action": "cargo_transport",
            "camera": "orbit",
            "cargo_count": 5,
            "bubbles": 0.7,
        },
    ),
    "mechanism": (
        "manim",
        "mechanism_sequence@1",
        {
            "title": "Illustrative cargo transport",
            "mechanism": "transport",
            "stages": ["Capture cargo", "Transport", "Release cargo"],
        },
    ),
    "network": (
        "manim",
        "network_graph@1",
        {
            "title": "Illustrative directed network",
            "nodes": [
                {"id": str(i), "label": label}
                for i, label in enumerate(["Input", "Control", "Transport", "Output"])
            ],
            "edges": [{"source": str(a), "target": str(b)} for a, b in [(0, 1), (1, 2), (2, 3)]],
        },
    ),
}


def encode(arguments: list[str], directory: Path) -> None:
    """Use the app's pinned FFmpeg image; no host installation is required."""
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--runtime",
            "runsc",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            "1g",
            "--cpus",
            "2",
            "--pids-limit",
            "64",
            "--tmpfs",
            "/tmp:size=64m,mode=1777,noexec,nosuid",
            "--mount",
            f"type=bind,src={directory.resolve()},dst=/benchmark",
            "--workdir",
            "/benchmark",
            "--entrypoint",
            "/usr/bin/timeout",
            "menumotion-compose:local",
            "120",
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            *arguments,
        ],
        check=True,
        timeout=130,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kit", choices=[*KITS, "all"], default="all")
    parser.add_argument("--final", action="store_true", help="Render 1080p final-quality samples")
    parser.add_argument(
        "--clip", action="store_true", help="Render every frame and encode previews"
    )
    parser.add_argument("--output", type=Path, default=Path(".cache/detailed-rendering"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    reports = []
    videos = []
    for name in KITS if args.kit == "all" else [args.kit]:
        adapter_name, template, params = KITS[name]
        adapter = get_adapter(adapter_name)
        spec = RenderSpec(
            adapter=adapter.name,
            adapter_version=adapter.version,
            template=template,
            params=params,
            inputs=[],
            timing=Timing(fps=30 if args.final else 15, frames=60 if args.final else 30),
            quality="final" if args.final else "preview",
            resolution=[1920, 1080] if args.final else [640, 360],
            alpha=False,
            seed=42,
        )
        chunks = (
            adapter.plan(spec)
            if args.clip
            else [
                Chunk(spec=spec, start_frame=at, end_frame=at + 1)
                for at in (0, spec.timing.frames // 2, spec.timing.frames - 1)
            ]
        )
        for chunk in chunks:
            print(f"Rendering {name} frame {chunk.start_frame} ({spec.quality})", flush=True)
            with tempfile.TemporaryDirectory(prefix="menumotion-benchmark-") as temporary:
                root = Path(temporary)
                inputs, output = root / "input", root / "output"
                inputs.mkdir()
                output.mkdir()
                (inputs / "request.json").write_text(chunk.model_dump_json())
                started = time.monotonic()
                result = run_ingest(
                    inputs,
                    output,
                    lambda: None,
                    threading.Event(),
                    image=SANDBOX_IMAGES[adapter_name],
                    memory="3g",
                    timeout_seconds=180,
                    output_size="16m",
                )
                if result.get("status") != "accepted":
                    raise RuntimeError(f"{name}: {result}")
                entry = next(f for f in result["files"] if f["path"] == "render-report.json")
                report = RenderResult.model_validate_json(
                    (output / "files" / entry["sha256"][7:]).read_bytes()
                )
                if any(not check.passed for check in adapter.verify(report, spec)):
                    raise RuntimeError(f"{name}: host verification failed")
                for item in report.files:
                    data = (output / "files" / item.sha256[7:]).read_bytes()
                    if digest(data) != item.sha256:
                        raise RuntimeError("Benchmark output checksum differs")
                    frame = int(item.name.removeprefix("frame-"))
                    (args.output / f"{name}-{spec.quality}-{frame:06}.png").write_bytes(data)
                reports.append(
                    {
                        "kit": name,
                        "spec": spec.model_dump(mode="json"),
                        "start_frame": chunk.start_frame,
                        "end_frame": chunk.end_frame,
                        "sandbox_seconds": round(time.monotonic() - started, 3),
                        "result": report.model_dump(mode="json"),
                    }
                )
        if args.clip:
            video = args.output / f"{name}-{spec.quality}.mp4"
            encode(
                [
                    "-framerate",
                    str(spec.timing.fps),
                    "-i",
                    f"{name}-{spec.quality}-%06d.png",
                    "-frames:v",
                    str(spec.timing.frames),
                    "-vf",
                    "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
                    "text='Illustration - renderer benchmark':fontsize=16:fontcolor=white:"
                    "box=1:boxcolor=black@0.7:x=12:y=h-th-12",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    video.name,
                ],
                args.output,
            )
            videos.append(video)
    if len(videos) > 1:
        ffmpeg_inputs = [arg for path in videos for arg in ("-i", path.name)]
        streams = "".join(f"[{i}:v]" for i in range(len(videos)))
        encode(
            [
                *ffmpeg_inputs,
                "-filter_complex",
                f"{streams}concat=n={len(videos)}:v=1:a=0[out]",
                "-map",
                "[out]",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                f"mixed-{'final' if args.final else 'preview'}.mp4",
            ],
            args.output,
        )
    report_path = args.output / f"{args.kit}-{'final' if args.final else 'preview'}-report.json"
    report_path.write_text(json.dumps(reports, indent=2))
    print(f"PASS: {len(reports)} sandbox samples; report in {args.output}", flush=True)


if __name__ == "__main__":
    main()
