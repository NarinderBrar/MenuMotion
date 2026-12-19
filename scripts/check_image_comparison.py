"""Real-queue paired-image acceptance; checks actual pixels, camera traces and source identities."""

import argparse
import io
import json
import threading
import time
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from menumotion_agent.adapters.image_compare import BINDINGS, provenance, trace
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.adapters.sdk import RenderResult
from menumotion_agent.main import Client, run_once
from menumotion_api.config import Settings
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_api.render_jobs import enqueue_render
from menumotion_pipeline.queue import Queue
from PIL import Image, ImageDraw

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing
from scripts.check_detailed_rendering import encode
from scripts.comparison_fixture import images, parameters


def check_pixels(spec: RenderSpec, output: Path, decoded: dict[str, Any]) -> int:
    """Check centre and off-centre pixels against an aspect-preserving source view."""
    error = 0
    if spec.params.get("registration"):
        return check_overlay_pixels(spec, output, decoded)
    guided = spec.params.get("focus") is not None
    for index in range(spec.timing.frames):
        state = trace(spec, {name: im.size for name, im in decoded.items()}, index)
        with Image.open(output / f"frame-{index:06}.png") as actual:
            rgb = actual.convert("RGB")
            for side, name in enumerate(BINDINGS):
                box = state["crops"][name]
                cw, ch = box[2] - box[0], box[3] - box[1]
                scale = min(7 / cw, (4.4 if guided else 6) / ch)
                for u, v in ((0.5, 0.5), (0.2, 0.2), (0.8, 0.8), (0.2, 0.8), (0.8, 0.2)):
                    expected = decoded[name].getpixel((box[0] + int(u * cw), box[1] + int(v * ch)))
                    world_x = (-3.85, 3.85)[side] + (u - 0.5) * cw * scale
                    world_y = (0.6 if guided else 0) + (0.5 - v) * ch * scale
                    x = round((world_x + 8) / 16 * spec.resolution[0])
                    y = round((4.5 - world_y) / 9 * spec.resolution[1])
                    observed = rgb.getpixel((x, y))
                    assert isinstance(observed, tuple) and isinstance(expected, tuple)
                    delta = max(abs(a - b) for a, b in zip(observed, expected, strict=True))
                    error = max(error, delta)
                    if delta > 4:
                        raise AssertionError(
                            f"Source pixels/aspect differ at {spec.quality}/{index}"
                        )
    return error


def check_overlay_pixels(spec: RenderSpec, output: Path, decoded: dict[str, Any]) -> int:
    """Independent source-coordinate samples; do not reuse the compositor to predict pixels."""
    from menumotion_agent.adapters.image_compare import Comparison
    from menumotion_agent.adapters.registered_overlay import geometry, opacity

    plan = Comparison.model_validate(spec.params).registration
    assert plan is not None
    bounds = geometry(plan, {k: v.size for k, v in decoded.items()})["bounds"]
    x0, y0, x1, y1 = bounds
    scale = min(14 / (x1 - x0), 4.6 / (y1 - y0))
    error = 0
    for index in range(spec.timing.frames):
        at = 1.0 if spec.quality == "still" else index / (spec.timing.frames - 1)
        alpha = opacity(plan, at)
        with Image.open(output / f"frame-{index:06}.png") as actual:
            rgb = actual.convert("RGB")
            for rx, ry in ((60, 40), (90, 80), (120, 140), (150, 200), (200, 120)):
                wx = (rx - (x0 + x1) / 2) * scale
                wy = 0.8 - (ry - (y0 + y1) / 2) * scale
                mx, my = (
                    (rx - plan.translation[0]) / plan.scale,
                    (ry - plan.translation[1]) / plan.scale,
                )
                left = decoded["figure"].getpixel((rx, ry))
                right = (
                    decoded["comparison"].getpixel((int(mx), int(my)))
                    if 0 <= mx < decoded["comparison"].width
                    and 0 <= my < decoded["comparison"].height
                    else left
                )
                assert isinstance(left, tuple) and isinstance(right, tuple)
                expected = tuple(
                    round(a * (1 - alpha) + b * alpha) for a, b in zip(left, right, strict=True)
                )
                observed = rgb.getpixel(
                    (round((wx + 8) / 16 * rgb.width), round((4.5 - wy) / 9 * rgb.height))
                )
                assert isinstance(observed, tuple)
                delta = max(abs(a - b) for a, b in zip(observed, expected, strict=True))
                error = max(error, delta)
                if delta > 4:
                    raise AssertionError(
                        f"Overlay alignment/blend differs at {spec.quality}/{index}: {delta}"
                    )
    return error


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".cache/image-comparison"))
    parser.add_argument("--resume-project", type=UUID)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        "postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        "127.0.0.1:9000",
        "menumotion-local",
        "local-development-only",
        "menumotion-private",
    )
    store, queue = ProjectStore(settings), Queue(settings.database_url)
    title = "Synthetic image comparison acceptance"
    project = (
        store.get(args.resume_project)
        if args.resume_project
        else store.create(title, is_fixture=True)
    )
    if not project.is_fixture or project.title != title or project.status != "created":
        raise ValueError("Only this script's unapproved synthetic fixture can be resumed")
    (args.output / "fixture.json").write_text(json.dumps({"project_id": str(project.id)}, indent=2))
    report: list[dict[str, Any]] = []
    qualities: tuple[Literal["still", "preview", "final"], ...] = ("still", "preview", "final")
    adapter = ManimAdapter()
    try:
        client = Client("local-session-creation")
        client.token = client.post(
            "/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)}
        )["token"]
        raw = images()
        for name, data in raw.items():
            (args.output / f"source-{name}.png").write_bytes(data)
        decoded = {name: Image.open(io.BytesIO(data)).convert("RGB") for name, data in raw.items()}
        artifacts = {
            name: store.put_artifact(
                project.id,
                data,
                mime="image/png",
                kind="original",
                producer="image-comparison-fixture",
            )
            for name, data in raw.items()
        }
        for mode in ("static", "zoom", "overlay"):
            params = (
                json.loads(Path("adapters/manim/examples/registered_overlay.json").read_text())
                if mode == "overlay"
                else parameters(mode == "zoom")
            )
            params.update({name + "_id": str(artifact.id) for name, artifact in artifacts.items()})
            for quality in qualities:
                tier = tier_settings(quality)
                spec = RenderSpec(
                    adapter="manim",
                    adapter_version=adapter.version,
                    template="image_compare@1",
                    params=params,
                    inputs=[
                        ArtifactRef(name=name, sha256=artifacts[name].sha256) for name in BINDINGS
                    ],
                    timing=Timing(fps=tier.fps, frames=tier.frames),
                    quality=quality,
                    resolution=list(tier.resolution),
                    alpha=False,
                    seed=42,
                )
                output = args.output / mode / quality
                output.mkdir(parents=True, exist_ok=True)
                (output / "spec.json").write_text(spec.model_dump_json(indent=2))
                checks: list[dict[str, Any]] = []
                for chunk in adapter.plan(spec):
                    # Long all-tier runs can outlive the five-minute worker session.
                    client.token = "local-session-creation"
                    client.token = client.post(
                        "/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)}
                    )["token"]
                    path = f"/v1/projects/{project.id}/render-chunks"
                    result = client.post(path, chunk.model_dump(mode="json"))
                    if not result["cache_hit"]:
                        if result.get("status") in {"failed", "cancelled"}:
                            with store.connection() as conn:
                                enqueue_render(conn, queue, project.id, chunk, retry=True)
                        if not run_once(client, threading.Event()):
                            raise AssertionError("Render did not execute")
                    cached = client.post(path, chunk.model_dump(mode="json"))
                    if not cached["cache_hit"]:
                        raise AssertionError("Comparison render did not complete")
                    rendered = RenderResult.model_validate(cached["result"]["render"])
                    assert all(c.passed for c in rendered.checks)
                    expected = provenance(
                        spec,
                        {name: im.size for name, im in decoded.items()},
                        list(range(chunk.start_frame, chunk.end_frame)),
                    )
                    assert all(rendered.tool_versions.get(k) == v for k, v in expected.items())
                    checks.extend(c.model_dump(mode="json") for c in rendered.checks)
                    with store.connection() as conn:
                        for item in rendered.files:
                            row = conn.execute(
                                "SELECT object_key FROM artifacts "
                                "WHERE project_id=%s AND sha256=%s",
                                (project.id, item.sha256),
                            ).fetchone()
                            assert row
                            stream = store.store.get_object(
                                settings.s3_bucket, str(row["object_key"])
                            )
                            try:
                                (output / item.path).write_bytes(stream.read())
                            finally:
                                stream.close()
                                stream.release_conn()
                    print(
                        f"{mode} {quality}: {chunk.start_frame}..{chunk.end_frame - 1}", flush=True
                    )
                error = check_pixels(spec, output, decoded)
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
                        output,
                    )
                report.append(
                    {
                        "mode": mode,
                        "quality": quality,
                        "frames": tier.frames,
                        "max_rgb_error": error,
                        "checks": checks,
                        "author_acceptance": "pending",
                    }
                )
                (args.output / "report.json").write_text(json.dumps(report, indent=2))
        sheet = Image.new("RGB", (640 * 4, 400 * 2), "#101827")
        draw = ImageDraw.Draw(sheet)
        for row_index, quality in enumerate(qualities[1:]):
            n = tier_settings(quality).frames
            for column, at in enumerate((0, 0.2, 0.5, 1)):
                index = round(at * (n - 1))
                with Image.open(args.output / "zoom" / quality / f"frame-{index:06}.png") as im:
                    sheet.paste(
                        im.convert("RGB").resize((640, 360)), (column * 640, row_index * 400)
                    )
                draw.text(
                    (column * 640 + 12, row_index * 400 + 370),
                    f"{quality} fraction {index / (n - 1):.3f}",
                    fill="white",
                )
        sheet.save(args.output / "contact-sheet.png")
        for quality in qualities[1:]:
            n = tier_settings(quality).frames
            sheet = Image.new("RGB", (640 * 4, 400), "#101827")
            for column, at in enumerate((0, 0.3, 0.6, 1)):
                with Image.open(
                    args.output / "overlay" / quality / f"frame-{round(at * (n - 1)):06}.png"
                ) as im:
                    sheet.paste(im.convert("RGB").resize((640, 360)), (column * 640, 0))
            sheet.save(args.output / f"overlay-{quality}-contact-sheet.png")
        print("PASS: both sources, shared views, whole endings and source RGB values verified")
    finally:
        with queue.connection() as conn:
            pending = conn.execute(
                "SELECT id FROM jobs WHERE project_id=%s AND status IN ('queued','leased')",
                (project.id,),
            ).fetchall()
        for job in pending:
            queue.cancel(project.id, job["id"], LOCAL_USER_ID)
        deadline = time.monotonic() + 40
        while True:
            try:
                store.delete(project.id)
                break
            except ProjectConflict:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)


if __name__ == "__main__":
    main()
