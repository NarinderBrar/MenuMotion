"""Render a synthetic action plan through the live queue; inspect pixels and save clips.

No model calls or changes to existing projects. Requires a rebuilt, running local stack.
Outputs are private review material, not scientific or author approval.
"""

import argparse
import json
import threading
import time
from pathlib import Path
from typing import Any, Literal

from menumotion_agent.adapters.cargo_actions import CargoPlan, state_at
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.main import Client, run_once
from menumotion_api.config import Settings
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_pipeline.queue import Queue
from PIL import Image, ImageDraw

from menumotion_specs.models import RenderSpec, Timing
from scripts.check_detailed_rendering import encode


def centroid(path: Path, *, cargo: bool) -> float:
    """Inspect actual object-colour pixels in the action lane, excluding annotations."""
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        points = []
        for y in range(int(rgb.height * 0.38), int(rgb.height * 0.62)):
            for x in range(rgb.width):
                pixel = rgb.getpixel((x, y))
                assert isinstance(pixel, tuple)
                r, g, b = pixel
                if (
                    (r > 180 and 100 < g < 190 and b < 70)
                    if cargo
                    else (r < 130 and g > 120 and b > 180)
                ):
                    points.append(x)
        if not points:
            raise AssertionError(f"Required {'cargo' if cargo else 'carrier'} missing: {path}")
        # During release the cargo briefly covers the carrier's right edge. Its
        # full outline bounds still locate the carrier without a biased centroid.
        return sum(points) / len(points) if cargo else (min(points) + max(points)) / 2


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".cache/cargo-actions"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    params = json.loads(Path("adapters/manim/examples/cargo_transport.json").read_text())
    plan = CargoPlan.model_validate(params)
    settings = Settings(
        database_url="postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        s3_endpoint="127.0.0.1:9000",
        s3_access_key="menumotion-local",
        s3_secret_key="local-development-only",
        s3_bucket="menumotion-private",
    )
    store = ProjectStore(settings)
    project = store.create("Synthetic cargo action acceptance", is_fixture=True)
    client = Client("local-session-creation")
    client.token = client.post(
        "/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)}
    )["token"]
    adapter = ManimAdapter()
    reports: list[dict[str, Any]] = []
    qualities: tuple[Literal["still", "preview", "final"], ...] = ("still", "preview", "final")
    try:
        for quality in qualities:
            tier = tier_settings(quality)
            spec = RenderSpec(
                adapter="manim",
                adapter_version=adapter.version,
                template="cargo_transport@1",
                params=params,
                inputs=[],
                timing=Timing(fps=tier.fps, frames=tier.frames),
                quality=quality,
                resolution=list(tier.resolution),
                alpha=False,
                seed=42,
            )
            directory = args.output / quality
            directory.mkdir(exist_ok=True)
            (directory / "spec.json").write_text(spec.model_dump_json(indent=2))
            checks = []
            for chunk in adapter.plan(spec):
                path = f"/v1/projects/{project.id}/render-chunks"
                first = client.post(path, chunk.model_dump(mode="json"))
                if not first["cache_hit"]:
                    if not run_once(client, threading.Event()):
                        raise AssertionError("Worker did not execute the synthetic render")
                cached = client.post(path, chunk.model_dump(mode="json"))
                if not cached["cache_hit"]:
                    raise AssertionError("Synthetic render failed or was not cached")
                render = cached["result"]["render"]
                checks.extend(render["checks"])
                with store.connection() as conn:
                    for item in render["files"]:
                        row = conn.execute(
                            "SELECT object_key FROM artifacts WHERE project_id=%s AND sha256=%s",
                            (project.id, item["sha256"]),
                        ).fetchone()
                        assert row
                        stream = store.store.get_object(settings.s3_bucket, str(row["object_key"]))
                        try:
                            (directory / item["path"]).write_bytes(stream.read())
                        finally:
                            stream.close()
                            stream.release_conn()
                print(f"{quality}: frames {chunk.start_frame}..{chunk.end_frame - 1}", flush=True)
            if any(not check["passed"] for check in checks):
                raise AssertionError("Adapter checks failed")
            errors = []
            for index in range(spec.timing.frames):
                at = 1.0 if quality == "still" else index / (spec.timing.frames - 1)
                expected = state_at(plan, at)
                for cargo, x in ((True, expected.cargo_x), (False, expected.carrier_x)):
                    actual = centroid(directory / f"frame-{index:06}.png", cargo=cargo)
                    error = abs(actual - (x + 8) / 16 * tier.resolution[0])
                    if error > 3:
                        raise AssertionError(
                            f"{quality} frame {index}: {'cargo' if cargo else 'carrier'} "
                            f"position differs by {error:.1f}px"
                        )
                    errors.append(error)
            if quality != "still":
                encode(
                    [
                        "-framerate",
                        str(tier.fps),
                        "-i",
                        "frame-%06d.png",
                        "-c:v",
                        "libx264",
                        "-pix_fmt",
                        "yuv420p",
                        "-crf",
                        "18",
                        "video.mp4",
                    ],
                    directory,
                )
            reports.append(
                {
                    "quality": quality,
                    "frames": spec.timing.frames,
                    "max_object_position_error_px": max(errors),
                    "checks": checks,
                    "author_acceptance": "pending",
                }
            )
        sheet = Image.new("RGB", (640 * 6, 400 * 2), "#101827")
        draw = ImageDraw.Draw(sheet)
        for row_index, quality in enumerate(qualities[1:]):
            n = tier_settings(quality).frames
            for column, at in enumerate((0.0, 0.2, 0.35, 0.525, 0.825, 1.0)):
                index = round(at * (n - 1))
                with Image.open(args.output / quality / f"frame-{index:06}.png") as image:
                    sheet.paste(image.resize((640, 360)), (640 * column, 400 * row_index))
                draw.text(
                    (column * 640 + 12, row_index * 400 + 370),
                    f"{quality}: {index / (n - 1):.3f}",
                    fill="white",
                )
        sheet.save(args.output / "contact-sheet.png")
        (args.output / "report.json").write_text(json.dumps(reports, indent=2))
        print("PASS: visible attachment, co-transport, release and held ending at both tiers")
    finally:
        queue = Queue(settings.database_url)
        with queue.connection() as conn:
            pending = conn.execute(
                "SELECT id FROM jobs WHERE project_id=%s AND status IN ('queued','leased')",
                (project.id,),
            ).fetchall()
        for job in pending:
            queue.cancel(project.id, job["id"], LOCAL_USER_ID)
        # run_once has stopped its sandbox. Let this fixture's issued URLs expire.
        deadline = time.monotonic() + 40
        while True:
            try:
                store.delete(project.id, LOCAL_USER_ID)
                break
            except ProjectConflict:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)


if __name__ == "__main__":
    main()
