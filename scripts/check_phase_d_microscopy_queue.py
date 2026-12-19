"""Real-queue acceptance for the Phase D native microscopy production template."""

import argparse
import hashlib
import io
import json
import math
import threading
import time
from pathlib import Path
from typing import Any, Literal, cast
from urllib.error import HTTPError
from uuid import UUID

from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.adapters.native_microscopy import (
    TEMPLATE,
    MicroscopyBinding,
    binding_params,
    decode_source,
    provenance,
    trace,
    validate_plan,
)
from menumotion_agent.adapters.scientific_image_inputs import DisplayWindow, preview, sha256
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

QUALITIES: tuple[Literal["still", "preview", "final"], ...] = ("still", "preview", "final")
NARRATION = (
    "Start with the raw source; now examine the Double Em mCherry cells field at L1; "
    "return to the whole source."
)
MAIN_BOX = (0.0, 0.55, 10.5, 4.9)
THUMB_BOX = (0.0, -2.45, 5.6, 1.7)


def post(client: Client, path: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = client.post(path, payload)
        assert isinstance(result, dict)
        return result
    except HTTPError as error:
        raise RuntimeError(f"POST {path} failed: {error.read().decode()}") from error


def pixel_error(
    spec: RenderSpec, display: Image.Image, frame: int, output: Path
) -> tuple[float, dict[str, Any]]:
    """Check rendered pixels against independently decoded source display values."""
    plan = MicroscopyBinding.model_validate(spec.params)
    state = trace(spec, display.size, frame)
    x0, y0, x1, y1 = state["crops"]["source"]
    crop_w, crop_h = x1 - x0, y1 - y0
    main_scale = min(MAIN_BOX[2] / crop_w, MAIN_BOX[3] / crop_h)
    main_size = (crop_w * main_scale, crop_h * main_scale)
    thumb_scale = min(THUMB_BOX[2] / display.width, THUMB_BOX[3] / display.height)
    thumb_size = (display.width * thumb_scale, display.height * thumb_scale)
    error = 0.0
    with Image.open(output / f"frame-{frame:06}.png") as actual:
        rendered = actual.convert("RGB")
        width, height = rendered.size
        panels = (
            ("main", (x0, y0, crop_w, crop_h), MAIN_BOX[:2], main_size),
            ("whole", (0, 0, display.width, display.height), THUMB_BOX[:2], thumb_size),
        )
        samples = {
            "main": ((0.2, 0.2), (0.8, 0.2), (0.5, 0.5), (0.2, 0.8), (0.8, 0.8)),
            "whole": ((0.1, 0.1), (0.85, 0.15), (0.1, 0.85), (0.85, 0.85)),
        }
        for name, source_box, center, size in panels:
            sx, sy, sw, sh = source_box
            for u, v in samples[name]:
                source_x = sx + min(sw - 1, int(u * sw))
                source_y = sy + min(sh - 1, int(v * sh))
                expected = display.getpixel((source_x, source_y))
                world_x = center[0] + (u - 0.5) * size[0]
                world_y = center[1] + (0.5 - v) * size[1]
                pixel_x = round((world_x + 8) / 16 * width)
                pixel_y = round((4.5 - world_y) / 9 * height)
                assert isinstance(expected, tuple)
                expected_rgb = cast(tuple[int, int, int], expected)
                observed = [
                    rendered.getpixel((pixel_x + dx, pixel_y + dy))
                    for dx in range(-3, 4)
                    for dy in range(-3, 4)
                ]
                assert all(isinstance(item, tuple) for item in observed)
                delta = min(
                    max(
                        abs(a - b)
                        for a, b in zip(expected_rgb, cast(tuple[int, int, int], item), strict=True)
                    )
                    for item in observed
                )
                error = max(error, float(delta))
                if delta > 8:
                    raise AssertionError(
                        f"Source pixels differ in {name} at {spec.quality}/{frame}: {delta}"
                    )
    return error, {"view": state["view"], "ending_state": state["ending_state"], "plan": plan}


def check_focus(spec: RenderSpec, display: Image.Image, focus: dict[str, Any]) -> dict[str, Any]:
    """Confirm whole-source endpoints and the declared relative guided view."""
    n = spec.timing.frames
    if spec.quality == "still":
        states = [trace(spec, display.size, 0)]
    else:
        mid = round((n - 1) / 2)
        states = [trace(spec, display.size, index) for index in (0, mid, n - 1)]
        guided = states[1]["view"]
        if not all(
            math.isclose(a, b, abs_tol=1e-6) for a, b in zip(guided, focus["region"], strict=True)
        ):
            raise AssertionError(f"Guided view differs from the declared region: {guided}")
    if states[0]["view"] != [0.0, 0.0, 1.0, 1.0]:
        raise AssertionError("Native source does not open on the whole source")
    if states[-1]["view"] != [0.0, 0.0, 1.0, 1.0]:
        raise AssertionError("Native source does not return to the whole source")
    if states[-1]["ending_state"] != "whole_source_with_context":
        raise AssertionError("Native source does not end with whole-source context")
    return {"frames": n, "states": states}


def contact_sheet(output: Path, quality: str, fractions: tuple[float, ...]) -> None:
    frames = sorted(output.glob("frame-*.png"))
    last = len(frames) - 1
    sheet = Image.new("RGB", (640 * len(fractions), 400), "#101827")
    draw = ImageDraw.Draw(sheet)
    for column, fraction in enumerate(fractions):
        with Image.open(frames[round(fraction * last)]) as image:
            sheet.paste(image.convert("RGB").resize((640, 360)), (column * 640, 0))
        draw.text(
            (column * 640 + 12, 370),
            f"{quality} fraction {fraction:.2f}",
            fill="white",
        )
    sheet.save(output / "contact-sheet.png")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path(".cache/phase-d/microscopy-queue"))
    parser.add_argument("--resume-project", type=UUID)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    benchmark = json.loads(args.benchmark.read_text())
    raw = args.source.read_bytes()
    if sha256(raw) != benchmark["source_sha256"]:
        raise ValueError("Native source differs from the frozen benchmark hash")
    if hashlib.md5(raw, usedforsecurity=False).hexdigest() != benchmark["repository_md5"]:
        raise ValueError("Native source differs from its repository checksum")
    paper = Path(benchmark["paper_pdf"])
    if sha256(paper.read_bytes()) != benchmark["paper_sha256"]:
        raise ValueError("Benchmark paper differs from its frozen source")

    settings = Settings(
        "postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        "127.0.0.1:9000",
        "menumotion-local",
        "local-development-only",
        "menumotion-private",
    )
    store, queue = ProjectStore(settings), Queue(settings.database_url)
    title = "Phase D native microscopy benchmark acceptance"
    project = (
        store.get(args.resume_project)
        if args.resume_project
        else store.create(title, is_fixture=True)
    )
    if not project.is_fixture or project.title != title or project.status != "created":
        raise ValueError("Only this script's unapproved synthetic fixture can be resumed")
    (args.output / "fixture.json").write_text(json.dumps({"project_id": str(project.id)}, indent=2))
    (args.output / "source.tif").write_bytes(raw)
    report: list[dict[str, Any]] = []
    adapter = ManimAdapter()
    _, input_report = preview(raw, benchmark["source_sha256"], DisplayWindow(**benchmark["window"]))
    (args.output / "input-report.json").write_text(json.dumps(input_report, indent=2) + "\n")
    try:
        client = Client("local-session-creation")
        client.token = post(
            client, "/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)}
        )["token"]
        artifact = store.put_artifact(
            project.id,
            raw,
            mime="image/tiff",
            kind="original",
            producer="phase-d-microscopy-benchmark",
        )
        params = binding_params(
            figure_id=benchmark["figure_id"],
            report=input_report,
            paper_sha256=benchmark["paper_sha256"],
            repository_file_id=benchmark["repository_file_id"],
            repository_md5=benchmark["repository_md5"],
            dataset_doi=benchmark["dataset_doi"],
            dataset_version=benchmark["dataset_version"],
            source_label=benchmark["source_label"],
            focus=benchmark["guided_focus"],
            source_artifact_id=str(artifact.id),
        )
        (args.output / "production-binding.json").write_text(json.dumps(params, indent=2) + "\n")
        with Image.open(io.BytesIO(raw)) as source:
            display = decode_source(MicroscopyBinding.model_validate(params), raw).convert("RGB")
            assert display.size == (source.width, source.height)
        display.save(args.output / "display-preview.png")

        for quality in QUALITIES:
            tier = tier_settings(quality)
            spec = RenderSpec(
                adapter="manim",
                adapter_version=adapter.version,
                template=TEMPLATE,
                params=params,
                inputs=[
                    ArtifactRef(
                        name="source", sha256=input_report["source_sha256"], visibility="private"
                    )
                ],
                timing=Timing(fps=tier.fps, frames=tier.frames),
                quality=quality,
                resolution=list(tier.resolution),
                alpha=False,
                seed=42,
            )
            if errors := validate_plan(spec, NARRATION, require_bound=True):
                raise ValueError("Production binding failed: " + "; ".join(errors))
            focus_check = check_focus(spec, display, benchmark["guided_focus"])
            output = args.output / quality
            output.mkdir(parents=True, exist_ok=True)
            (output / "spec.json").write_text(spec.model_dump_json(indent=2))
            checks: list[dict[str, Any]] = []
            max_error = 0.0
            for chunk in adapter.plan(spec):
                client.token = "local-session-creation"
                client.token = post(
                    client, "/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)}
                )["token"]
                path = f"/v1/projects/{project.id}/render-chunks"
                result = post(client, path, chunk.model_dump(mode="json"))
                if not result["cache_hit"]:
                    if result.get("status") in {"failed", "cancelled"}:
                        with store.connection() as conn:
                            enqueue_render(conn, queue, project.id, chunk, retry=True)
                    if not run_once(client, threading.Event()):
                        raise AssertionError("Render did not execute")
                cached = post(client, path, chunk.model_dump(mode="json"))
                if not cached["cache_hit"]:
                    raise AssertionError("Microscopy render did not complete")
                rendered = RenderResult.model_validate(cached["result"]["render"])
                assert all(c.passed for c in rendered.checks)
                indices = list(range(chunk.start_frame, chunk.end_frame))
                expected = provenance(spec, display.size, indices)
                assert all(rendered.tool_versions.get(k) == v for k, v in expected.items())
                checks.extend(c.model_dump(mode="json") for c in rendered.checks)
                with store.connection() as conn:
                    for item in rendered.files:
                        row = conn.execute(
                            "SELECT object_key FROM artifacts WHERE project_id=%s AND sha256=%s",
                            (project.id, item.sha256),
                        ).fetchone()
                        assert row
                        stream = store.store.get_object(settings.s3_bucket, str(row["object_key"]))
                        try:
                            (output / item.path).write_bytes(stream.read())
                        finally:
                            stream.close()
                            stream.release_conn()
                for frame in indices:
                    frame_error, _ = pixel_error(spec, display, frame, output)
                    max_error = max(max_error, frame_error)
                print(f"{quality}: {chunk.start_frame}..{chunk.end_frame - 1}", flush=True)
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
                contact_sheet(
                    output,
                    quality,
                    (0.0, 0.2, 0.5, 1.0) if quality == "preview" else (0.0, 0.3, 0.6, 1.0),
                )
            report.append(
                {
                    "quality": quality,
                    "frames": tier.frames,
                    "resolution": list(tier.resolution),
                    "focus_check": focus_check,
                    "max_rgb_error": max_error,
                    "checks": checks,
                    "author_acceptance": "pending",
                }
            )
            (args.output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(
            "PASS: real-queue still/preview/final preserved raw TIFF values, declared window, "
            "guided focus and whole-source ending. Author acceptance pending."
        )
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
