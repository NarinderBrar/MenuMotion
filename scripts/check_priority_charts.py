"""Real-queue synthetic chart stills/clips, actual-artist/source verification and review sheets."""

import argparse
import json
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter
from menumotion_agent.adapters.priority_charts import TEMPLATES
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import RenderResult
from menumotion_agent.main import Client, run_once
from menumotion_api.config import Settings
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_api.render_jobs import enqueue_render
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import read_result, write_result
from menumotion_pipeline.queue import Queue
from PIL import Image, ImageDraw
from psycopg.types.json import Jsonb

from menumotion_specs.models import ArtifactRef, DatasetAnchor, DatasetEvidence, RenderSpec, Timing
from scripts.check_detailed_rendering import encode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".cache/priority-charts"))
    parser.add_argument("--template", choices=sorted(TEMPLATES))
    parser.add_argument(
        "--resume-project", type=UUID, help="Resume this script's synthetic fixture"
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    examples = json.loads(Path("adapters/matplotlib/examples/priority_charts.json").read_text())
    settings = Settings(
        "postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        "127.0.0.1:9000",
        "menumotion-local",
        "local-development-only",
        "menumotion-private",
    )
    store = ProjectStore(settings)
    title = "Synthetic priority chart acceptance"
    project = (
        store.get(args.resume_project)
        if args.resume_project
        else store.create(title, is_fixture=True)
    )
    if not project.is_fixture or project.title != title:
        raise ValueError("Only this script's synthetic acceptance fixture can be resumed")
    queue = Queue(settings.database_url)
    with store.connection() as conn:
        if conn.execute(
            "SELECT 1 FROM jobs WHERE project_id=%s AND kind!='render_chunk' LIMIT 1", (project.id,)
        ).fetchone():
            raise ValueError("Acceptance recovery cannot touch projects with other job types")
    (args.output / "fixture.json").write_text(
        json.dumps({"project_id": str(project.id), "synthetic": True}, indent=2)
    )
    reports: list[dict[str, Any]] = []
    qualities: tuple[Literal["still", "preview", "final"], ...] = ("still", "preview", "final")
    adapter = MatplotlibAdapter()
    try:
        client = Client("local-session-creation")

        def renew_session() -> None:
            # Worker sessions expire after 300 s; the full acceptance run takes longer.
            client.token = "local-session-creation"
            client.token = client.post(
                "/v1/worker-sessions", {"pool": "cpu", "project_id": str(project.id)}
            )["token"]

        # Each template's example, plus the smoothed violin summary over the same box rows.
        violin = examples["distribution_compare@1"]
        cases = [(t.split("@")[0], t, examples[t]) for t in sorted(TEMPLATES)] + [
            (
                "distribution_violin",
                "distribution_compare@1",
                {**violin, "params": {**violin["params"], "summary": "violin_scott"}},
            )
        ]
        cases = [c for c in cases if args.template in (None, c[1])]
        for name, template, example in cases:
            dataset = DatasetEvidence(
                id="fixture",
                description="Synthetic source values only",
                evidence_label="recorded_data",
                units=example["units"],
                source=DatasetAnchor(
                    dataset_hash=digest(json.dumps(example["rows"]).encode()),
                    columns=list(example["rows"][0]),
                ),
            )
            raw = build_result(dataset, example["rows"])
            metadata, columns = read_result(raw)
            metadata["synthetic_fixture"] = True
            raw = write_result(metadata, columns)
            artifact = store.put_artifact(
                project.id,
                raw,
                mime="application/x-npz",
                kind="derived",
                producer="priority-chart-acceptance",
            )
            with store.connection() as conn:
                conn.execute(
                    "INSERT INTO canonical_results "
                    "(project_id,dataset_hash,builder_version,artifact_id,sha256,metadata) "
                    "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (
                        project.id,
                        dataset.source.dataset_hash,
                        metadata["builder_version"],
                        artifact.id,
                        artifact.sha256,
                        Jsonb(metadata),
                    ),
                )
            for quality in qualities:
                tier = tier_settings(quality)
                spec = RenderSpec(
                    adapter="matplotlib",
                    adapter_version=adapter.version,
                    template=template,
                    params=example["params"],
                    inputs=[ArtifactRef(name="results", sha256=artifact.sha256)],
                    quality=quality,
                    resolution=list(tier.resolution),
                    timing=Timing(fps=tier.fps, frames=tier.frames),
                    alpha=False,
                    seed=42,
                )
                output = args.output / name / quality
                output.mkdir(parents=True, exist_ok=True)
                (output / "spec.json").write_text(spec.model_dump_json(indent=2))
                (output / "source.npz").write_bytes(raw)
                checks: list[dict[str, Any]] = []
                with tempfile.TemporaryDirectory(prefix="menumotion-chart-source-") as temporary:
                    mounted = Path(temporary)
                    (mounted / "results").write_bytes(raw)
                    verifier = MatplotlibAdapter(mounted)
                    for chunk in adapter.plan(spec):
                        path = f"/v1/projects/{project.id}/render-chunks"
                        first = client.post(path, chunk.model_dump(mode="json"))
                        if not first["cache_hit"] and first.get("status") in {
                            "failed",
                            "cancelled",
                        }:
                            with store.connection() as conn:
                                enqueue_render(conn, queue, project.id, chunk, retry=True)
                        if not first["cache_hit"]:
                            renew_session()
                        if not first["cache_hit"] and not run_once(client, threading.Event()):
                            raise AssertionError("Synthetic render did not execute")
                        cached = client.post(path, chunk.model_dump(mode="json"))
                        if not cached["cache_hit"]:
                            raise AssertionError("Synthetic chart render failed")
                        result = RenderResult.model_validate(cached["result"]["render"])
                        verified = verifier.verify(result, spec)
                        if any(not check.passed for check in verified):
                            raise AssertionError(
                                "Actual plotted values differ from canonical source"
                            )
                        checks.extend(check.model_dump(mode="json") for check in verified)
                        with store.connection() as conn:
                            for item in result.files:
                                row = conn.execute(
                                    "SELECT object_key FROM artifacts WHERE project_id=%s "
                                    "AND sha256=%s",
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
                            f"{template} {quality}: {chunk.start_frame}..{chunk.end_frame - 1}",
                            flush=True,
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
                        output,
                    )
                reports.append(
                    {
                        "case": name,
                        "template": template,
                        "quality": quality,
                        "frames": tier.frames,
                        "source_sha256": artifact.sha256,
                        "checks": checks,
                        "author_acceptance": "pending",
                    }
                )
            sheet = Image.new("RGB", (640 * 4, 400 * 2), "#101827")
            text = ImageDraw.Draw(sheet)
            for row_index, quality in enumerate(qualities[1:]):
                n = tier_settings(quality).frames
                for column, at in enumerate((0.0, 0.45, 0.78, 1.0)):
                    index = round(at * (n - 1))
                    path = args.output / name / quality / f"frame-{index:06}.png"
                    with Image.open(path) as image:
                        sheet.paste(
                            image.convert("RGB").resize((640, 360)), (640 * column, 400 * row_index)
                        )
                    text.text(
                        (column * 640 + 12, row_index * 400 + 370),
                        f"{quality} fraction {index / (n - 1):.3f}",
                        fill="white",
                    )
            sheet.save(args.output / name / "contact-sheet.png")
        selected = [name for name, _, _ in cases]
        for quality in qualities[1:]:
            playlist = args.output / f"{quality}-clips.txt"
            playlist.write_text(
                "".join(f"file '{name}/{quality}/video.mp4'\n" for name in selected)
            )
            encode(
                [
                    "-f",
                    "concat",
                    "-safe",
                    "1",
                    "-i",
                    playlist.name,
                    "-c",
                    "copy",
                    f"{quality}-examples.mp4",
                ],
                args.output,
            )
        (args.output / "report.json").write_text(json.dumps(reports, indent=2))
        print(
            "PASS: stills and clips match source values, intervals and masks; author review pending"
        )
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
                store.delete(project.id)
                break
            except ProjectConflict:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)


if __name__ == "__main__":
    main()
