"""Render the equation and pipeline action kits through the live queue and inspect pixels.

No model calls or changes to existing projects. Requires a rebuilt, running local stack.
Every frame is compared with the plan state: highlight presence and label row for the
equation; token position and highlighted stage for the pipeline. Outputs are private
review material, not scientific or author approval.
"""

import argparse
import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from menumotion_agent.adapters import equation_actions, linear_model_actions, pipeline_actions
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.main import Client, run_once
from menumotion_api.config import Settings
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_pipeline.queue import Queue
from PIL import Image, ImageDraw

from menumotion_specs.models import ArtifactRef, RenderSpec, Timing
from scripts.check_detailed_rendering import encode

EXPRESSION = rb"F_d = 6\pi\mu R v"
Pixel = tuple[int, int, int]


def accent(p: Pixel) -> bool:  # #fbbf24 highlight and label colour
    return p[0] > 220 and 165 < p[1] < 215 and p[2] < 90


def token(p: Pixel) -> bool:  # #E69F00 travelling token
    return p[0] > 200 and 125 < p[1] < 175 and p[2] < 30


def pixels(path: Path, test: Callable[[Pixel], bool], rows: tuple[float, float]) -> list[int]:
    """x positions of matching pixels within a band of rows (fractions from the top)."""
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        found = []
        for y in range(int(rgb.height * rows[0]), int(rgb.height * rows[1])):
            for x in range(0, rgb.width, 2):
                value = rgb.getpixel((x, y))
                assert isinstance(value, tuple)
                if test((value[0], value[1], value[2])):
                    found.append(x)
        return found


def check_equation(path: Path, plan: equation_actions.EquationPlan, at: float) -> dict[str, Any]:
    state = equation_actions.state_at(plan, at)
    equation = pixels(path, accent, (0.15, 0.62))
    label = pixels(path, accent, (0.68, 0.86))
    if state.highlighted is not None and (len(equation) < 20 or len(label) < 20):
        raise AssertionError(f"{path.name}: planned highlight {state.highlighted} not visible")
    if state.highlighted is None and (len(equation) > 4 or len(label) > 4):
        raise AssertionError(f"{path.name}: highlight shown outside its window")
    return {"highlighted": state.highlighted, "accent_pixels": len(equation) + len(label)}


def check_pipeline(
    path: Path, plan: pipeline_actions.PipelinePlan, at: float, width: int
) -> dict[str, Any]:
    state = pipeline_actions.state_at(plan, at)
    count = len(plan.stages)
    found = pixels(path, token, (0.6, 0.7))
    error = 0.0
    if state.token is None:
        if len(found) > 4:
            raise AssertionError(f"{path.name}: token shown outside the trace window")
    else:
        if not found:
            raise AssertionError(f"{path.name}: planned token missing")
        expected = (pipeline_actions.x_of(state.token, count) + 8) / 16 * width
        error = abs(sum(found) / len(found) - expected)
        if error > 4:
            raise AssertionError(f"{path.name}: token position differs by {error:.1f}px")
    outline = pixels(path, accent, (0.38, 0.62))
    if state.highlighted is None:
        if len(outline) > 4:
            raise AssertionError(f"{path.name}: stage highlight outside its window")
    else:
        index = [s.id for s in plan.stages].index(state.highlighted)
        expected = (pipeline_actions.x_of(index, count) + 8) / 16 * width
        if not outline or abs((min(outline) + max(outline)) / 2 - expected) > 6:
            raise AssertionError(f"{path.name}: highlight is not on stage {state.highlighted}")
    return {"token": state.token, "token_error_px": error, "highlighted": state.highlighted}


def curve_pixel(p: Pixel) -> bool:
    return 50 < p[0] < 120 and 150 < p[1] < 210 and p[2] > 200


def check_model(
    path: Path, plan: linear_model_actions.ModelPlan, at: float, directory: Path, count: int
) -> dict[str, Any]:
    state = linear_model_actions.state_at(plan, at)
    found = pixels(path, curve_pixel, (0.1, 0.8))
    if state["curve"] == 0:
        if found:
            raise AssertionError(f"{path.name}: model curve drawn before plot action")
    else:
        final = pixels(directory / f"frame-{count - 1:06}.png", curve_pixel, (0.1, 0.8))
        if not found or not final:
            raise AssertionError(f"{path.name}: computed curve missing")
        expected = min(final) + (max(final) - min(final)) * state["curve"]
        if abs(max(found) - expected) > 5:
            raise AssertionError(f"{path.name}: model curve endpoint differs from timed reveal")
    # Each algebra step occupies a separate row on the left. Test actual white glyphs.
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        for step, y in enumerate((2.3, 0.6, -1.1)):
            box = rgb.crop(
                (
                    0,
                    int((4.5 - y - 0.65) / 9 * rgb.height),
                    int(rgb.width * 0.44),
                    int((4.5 - y + 0.65) / 9 * rgb.height),
                )
            )
            white = 0
            for py in range(box.height):
                for px in range(box.width):
                    pixel = box.getpixel((px, py))
                    assert isinstance(pixel, tuple)
                    if min(pixel) > 190:
                        white += 1
            if (white > 8) != (step <= state["step"]):
                raise AssertionError(f"{path.name}: algebra step {step} visibility differs")
    return {**state, "curve_pixels": len(found)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".cache/explain-actions"))
    parser.add_argument("--resume-project", type=UUID)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        database_url="postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        s3_endpoint="127.0.0.1:9000",
        s3_access_key="menumotion-local",
        s3_secret_key="local-development-only",
        s3_bucket="menumotion-private",
    )
    store = ProjectStore(settings)
    title = "Synthetic equation and pipeline action acceptance"
    project = (
        store.get(args.resume_project)
        if args.resume_project
        else store.create(title, is_fixture=True)
    )
    if not project.is_fixture or project.title != title or project.status != "created":
        raise ValueError("Only this script's unapproved synthetic fixture can be resumed")
    (args.output / "fixture.json").write_text(json.dumps({"project_id": str(project.id)}, indent=2))
    client = Client("local-session-creation")

    def renew_session() -> None:
        # Worker sessions expire after 300 s; renew before each leased job.
        client.token = "local-session-creation"
        client.token = client.post(
            "/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)}
        )["token"]

    adapter = ManimAdapter()
    reports: list[dict[str, Any]] = []
    qualities: tuple[Literal["still", "preview", "final"], ...] = ("still", "preview", "final")
    try:
        equation_artifact = store.put_artifact(
            project.id, EXPRESSION, mime="text/plain", kind="derived", producer="explain-fixture"
        )
        for name, template in (
            ("equation_explain", equation_actions.TEMPLATE),
            ("pipeline_trace", pipeline_actions.TEMPLATE),
            ("linear_model_explain", linear_model_actions.TEMPLATE),
        ):
            params = json.loads(Path(f"adapters/manim/examples/{name}.json").read_text())
            model_plan = (
                linear_model_actions.ModelPlan.model_validate(params)
                if template == linear_model_actions.TEMPLATE
                else None
            )
            if model_plan is not None:
                equation_artifact = store.put_artifact(
                    project.id,
                    linear_model_actions.expression(model_plan).encode(),
                    mime="text/plain",
                    kind="derived",
                    producer="explain-fixture",
                )
            if template in (equation_actions.TEMPLATE, linear_model_actions.TEMPLATE):
                # As preview preflight does: bind the stored, project-owned equation input.
                params["equation_id"] = str(equation_artifact.id)
            equation_plan = (
                equation_actions.EquationPlan.model_validate(params)
                if template == equation_actions.TEMPLATE
                else None
            )
            pipeline_plan = (
                pipeline_actions.PipelinePlan.model_validate(params)
                if template == pipeline_actions.TEMPLATE
                else None
            )
            inputs = (
                [ArtifactRef(name="equation", sha256=equation_artifact.sha256)]
                if equation_plan is not None or model_plan is not None
                else []
            )
            for quality in qualities:
                tier = tier_settings(quality)
                spec = RenderSpec(
                    adapter="manim",
                    adapter_version=adapter.version,
                    template=template,
                    params=params,
                    inputs=inputs,
                    timing=Timing(fps=tier.fps, frames=tier.frames),
                    quality=quality,
                    resolution=list(tier.resolution),
                    alpha=False,
                    seed=42,
                )
                directory = args.output / name / quality
                directory.mkdir(parents=True, exist_ok=True)
                (directory / "spec.json").write_text(spec.model_dump_json(indent=2))
                checks = []
                for chunk in adapter.plan(spec):
                    path = f"/v1/projects/{project.id}/render-chunks"
                    renew_session()
                    first = client.post(path, chunk.model_dump(mode="json"))
                    if not first["cache_hit"] and not run_once(client, threading.Event()):
                        raise AssertionError("Worker did not execute the synthetic render")
                    cached = client.post(path, chunk.model_dump(mode="json"))
                    if not cached["cache_hit"]:
                        raise AssertionError("Synthetic render failed or was not cached")
                    render = cached["result"]["render"]
                    checks.extend(render["checks"])
                    with store.connection() as conn:
                        for item in render["files"]:
                            row = conn.execute(
                                "SELECT object_key FROM artifacts "
                                "WHERE project_id=%s AND sha256=%s",
                                (project.id, item["sha256"]),
                            ).fetchone()
                            assert row
                            stream = store.store.get_object(
                                settings.s3_bucket, str(row["object_key"])
                            )
                            try:
                                (directory / item["path"]).write_bytes(stream.read())
                            finally:
                                stream.close()
                                stream.release_conn()
                    print(
                        f"{name} {quality}: {chunk.start_frame}..{chunk.end_frame - 1}", flush=True
                    )
                if any(not check["passed"] for check in checks):
                    raise AssertionError("Adapter checks failed")
                frames = []
                for index in range(spec.timing.frames):
                    at = 1.0 if quality == "still" else index / (spec.timing.frames - 1)
                    frame = directory / f"frame-{index:06}.png"
                    frames.append(
                        check_model(frame, model_plan, at, directory, spec.timing.frames)
                        if model_plan is not None
                        else check_equation(frame, equation_plan, at)
                        if equation_plan is not None
                        else check_pipeline(frame, pipeline_plan, at, tier.resolution[0])  # type: ignore[arg-type]
                    )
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
                        "case": name,
                        "quality": quality,
                        "frames": spec.timing.frames,
                        "frame_checks": frames,
                        "checks": checks,
                        "author_acceptance": "pending",
                    }
                )
            sheet = Image.new("RGB", (640 * 5, 400 * 2), "#101827")
            draw = ImageDraw.Draw(sheet)
            for row_index, quality in enumerate(qualities[1:]):
                n = tier_settings(quality).frames
                for column, at in enumerate((0.0, 0.25, 0.5, 0.8, 1.0)):
                    index = round(at * (n - 1))
                    path = args.output / name / quality / f"frame-{index:06}.png"
                    with Image.open(path) as image:
                        sheet.paste(image.resize((640, 360)), (640 * column, 400 * row_index))
                    draw.text(
                        (column * 640 + 12, row_index * 400 + 370),
                        f"{quality}: {index / (n - 1):.3f}",
                        fill="white",
                    )
            sheet.save(args.output / name / "contact-sheet.png")
        (args.output / "report.json").write_text(json.dumps(reports, indent=2))
        print("PASS: planned highlights, labels, token positions and clean endings at all tiers")
    finally:
        queue = Queue(settings.database_url)
        with queue.connection() as conn:
            pending = conn.execute(
                "SELECT id FROM jobs WHERE project_id=%s AND status IN ('queued','leased')",
                (project.id,),
            ).fetchall()
        for job in pending:
            queue.cancel(project.id, UUID(str(job["id"])), LOCAL_USER_ID)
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
