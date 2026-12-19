"""Opt-in real queue, gVisor and object-storage checks for all Matplotlib tiers."""

import csv
import io
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter, png_matches
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import RenderResult
from menumotion_agent.main import Client, run_once
from menumotion_api.jobs import queue_store
from menumotion_api.main import create_app
from menumotion_api.profile import ProfileStore, profile_store
from menumotion_api.projects import ProjectStore, project_store
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import read_result, write_result
from menumotion_pipeline.queue import Queue

from menumotion_specs.models import ArtifactRef, DatasetAnchor, DatasetEvidence, RenderSpec, Timing


def image_available() -> bool:
    if os.environ.get("MENUMOTION_INTEGRATION") != "1":
        return False
    try:
        return (
            subprocess.run(
                ["docker", "image", "inspect", "menumotion-matplotlib:local"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(
    not image_available(),
    reason="Requires MENUMOTION_INTEGRATION=1 and menumotion-matplotlib:local",
)


@pytest.mark.parametrize(
    "template",
    [
        "line_reveal@1",
        "scatter_fit@1",
        "bar_compare@1",
        "benchmark_compare@1",
        "heatmap_reveal@1",
        "histogram_reveal@1",
        "distribution_compare@1",
    ],
)
@pytest.mark.parametrize("quality", ["still", "preview", "final"])
def test_matplotlib_queue_and_cache(
    core: ProjectStore,
    tmp_path: Path,
    template: str,
    quality: Literal["still", "preview", "final"],
) -> None:
    project = core.create("Synthetic Matplotlib integration", is_fixture=True)
    adapter = MatplotlibAdapter()
    tier = tier_settings(quality)
    # Real staging CSV only; never read the eval truth directory.
    fixture = Path("evals/fixtures/janus-feedback/package/data/speed_vs_fuel.csv")
    with fixture.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    x_name, y_name = "h2o2_wt_pct", "speed_um_per_s"
    dataset = DatasetEvidence(
        id="speed",
        description="Staging speed versus fuel data",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash=digest(fixture.read_bytes()), columns=list(rows[0])),
        units={
            "particle_id": "1",
            x_name: "wt%",
            y_name: "um/s",
            "n_frames": "1",
            "temperature_C": "degC",
        },
    )
    from menumotion_agent.adapters.priority_charts import TEMPLATES

    priority_example = None
    if template in TEMPLATES:
        priority_example = json.loads(
            Path("adapters/matplotlib/examples/priority_charts.json").read_text()
        )[template]
        rows = priority_example["rows"]
        dataset = DatasetEvidence(
            id="fixture",
            description="Synthetic categorical chart source",
            evidence_label="recorded_data",
            source=DatasetAnchor(
                dataset_hash=digest(json.dumps(rows).encode()), columns=list(rows[0])
            ),
            units=priority_example["units"],
        )
        from menumotion_agent.adapters.priority_charts import column_roles

        y_name = column_roles(template, priority_example["params"])[1][0]
    metadata, original_columns = read_result(build_result(dataset, rows))
    metadata["evidence_label"] = "recorded_data"
    data = write_result(metadata, original_columns)
    artifact_id = uuid4()
    sha = digest(data)
    key = f"projects/{project.id}/objects/{sha[7:]}"
    core.store.put_object(
        core.settings.s3_bucket, key, io.BytesIO(data), len(data), content_type="application/x-npz"
    )
    from psycopg.types.json import Jsonb

    with core.connection() as conn:
        conn.execute(
            "INSERT INTO artifacts "
            "(id,project_id,sha256,object_key,mime,size_bytes,kind,producer) "
            "VALUES (%s,%s,%s,%s,'application/x-npz',%s,'derived','canonical-csv-v1')",
            (artifact_id, project.id, sha, key, len(data)),
        )
        conn.execute(
            "INSERT INTO canonical_results "
            "(project_id,dataset_hash,builder_version,artifact_id,sha256,metadata) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (
                project.id,
                metadata["dataset_hash"],
                metadata["builder_version"],
                artifact_id,
                sha,
                Jsonb(metadata),
            ),
        )
    params: dict[str, Any] = {"dataset_id": "speed", "x": x_name, "y": y_name}
    if priority_example is not None:
        params = priority_example["params"]
    if template == "scatter_fit@1":
        params["fit"] = "saturating"
    inputs = [ArtifactRef(name="results", sha256=sha)]
    mounted = tmp_path / "input"
    mounted.mkdir()
    (mounted / "results").write_bytes(data)
    spec = RenderSpec(
        adapter="matplotlib",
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
    chunks = adapter.plan(spec)
    queue = Queue(core.settings.database_url)
    app = create_app(lambda: None)
    app.dependency_overrides[queue_store] = lambda: queue
    app.dependency_overrides[project_store] = lambda: core
    app.dependency_overrides[profile_store] = lambda: ProfileStore(core.settings.database_url)
    with TestClient(app, base_url="http://127.0.0.1:8000") as http:
        headers = {"X-MenuMotion-Local-Request": "1"}
        path = f"/v1/projects/{project.id}/render-chunks"
        session = http.post(
            "/v1/worker-sessions",
            json={"pool": "cpu", "project_id": str(project.id)},
            headers=headers,
        ).json()["token"]

        class LocalClient(Client):
            def post(
                self, path: str, body: dict[str, object] | None = None, token: str | None = None
            ) -> Any:
                response = http.post(
                    path,
                    json=body or {},
                    headers={
                        **headers,
                        "Authorization": "Bearer " + (token or self.token),
                    },
                )
                assert response.status_code < 300, response.text
                return response.json() if response.content else None

        client = LocalClient(session)
        for chunk in chunks:
            first = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
            assert first.status_code == 200, first.text
            assert first.json()["cache_hit"] is False
            pending = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
            assert pending.json()["job_id"] == first.json()["job_id"]
            assert run_once(client, threading.Event())
            second = http.post(path, json=chunk.model_dump(mode="json"), headers=headers)
            assert second.status_code == 200, second.text
            assert second.json()["cache_hit"] is True, second.text
            assert second.json()["cache_key"] == first.json()["cache_key"]
            render = RenderResult.model_validate_json(json.dumps(second.json()["result"]["render"]))
            assert all(check.passed for check in render.checks)
            assert len(render.files) == chunk.end_frame - chunk.start_frame
            verifier = MatplotlibAdapter(mounted)
            assert all(c.passed for c in verifier.verify(render, spec))
            changed_columns = {name: values.copy() for name, values in original_columns.items()}
            changed_y = [float(v) for v in changed_columns[y_name]]
            # A histogram only changes when an observation crosses a bin edge; the
            # fixture's first bin [0, 1) is empty, so moving one value there must fail.
            changed_y[0] = 0.0 if template == "histogram_reveal@1" else changed_y[0] + 0.125
            changed_columns[y_name] = changed_y
            changed = write_result(metadata, changed_columns)
            (mounted / "results").write_bytes(changed)
            changed_spec = spec.model_copy(deep=True)
            changed_spec.inputs[0].sha256 = digest(changed)
            assert any(
                c.code == "plotted_values" and not c.passed
                for c in verifier.verify(render, changed_spec)
            )
            (mounted / "results").write_bytes(data)
            with core.connection() as conn:
                for item in render.files:
                    row = conn.execute(
                        "SELECT object_key,producer FROM artifacts "
                        "WHERE project_id=%s AND sha256=%s",
                        (project.id, item.sha256),
                    ).fetchone()
                    assert row is not None and row["producer"] == "matplotlib-render-v1"
                    response = core.store.get_object(
                        core.settings.s3_bucket, str(row["object_key"])
                    )
                    try:
                        content = response.read()
                        assert digest(content) == item.sha256
                        assert png_matches(content, spec)
                    finally:
                        response.close()
                        response.release_conn()
        assert queue.lease(session) is None
        with core.connection() as conn:
            assert conn.execute(
                "SELECT count(*) AS n FROM jobs WHERE project_id=%s", (project.id,)
            ).fetchone() == {"n": len(chunks)}


@pytest.mark.parametrize(
    "template",
    [
        "bar_compare@1",
        "benchmark_compare@1",
        "heatmap_reveal@1",
        "histogram_reveal@1",
        "distribution_compare@1",
    ],
)
def test_priority_source_preflight(core: ProjectStore, template: str) -> None:
    from menumotion_api.previews import bind_visual_inputs
    from menumotion_api.revision_rules import checked_document
    from psycopg.types.json import Jsonb
    from scripts.check_local_revisions import fixture_document

    from menumotion_specs.models import Narration, RowFilter, SceneSpec, SourceRef, Visual

    project = core.create("Synthetic frozen chart source preflight", is_fixture=True)
    example = json.loads(Path("adapters/matplotlib/examples/priority_charts.json").read_text())[
        template
    ]
    dataset = DatasetEvidence(
        id="fixture",
        description="Synthetic categorical source",
        evidence_label="recorded_data",
        source=DatasetAnchor(
            dataset_hash=digest(json.dumps(example["rows"]).encode()),
            columns=list(example["units"]),
        ),
        units=example["units"],
    )
    raw = build_result(dataset, example["rows"])
    metadata, _ = read_result(raw)
    artifact = core.put_artifact(
        project.id,
        raw,
        mime="application/x-npz",
        kind="derived",
        producer="chart-source-preflight-fixture",
    )
    with core.connection() as conn:
        conn.execute(
            "INSERT INTO canonical_results "
            "(project_id,dataset_hash,builder_version,artifact_id,sha256,metadata) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (
                project.id,
                dataset.source.dataset_hash,
                metadata["builder_version"],
                artifact.id,
                artifact.sha256,
                Jsonb(metadata),
            ),
        )
    document = checked_document(fixture_document(project.id))
    document.evidence.items.append(dataset)
    scene = SceneSpec(
        id="source-chart",
        title="Source chart",
        evidence_label="recorded_data",
        narration=Narration(
            source="script",
            start=0,
            end=10,
            text="The source values appear. Compare the selected category.",
        ),
        sources=[SourceRef(evidence_id=dataset.id, anchor=dataset.source)],
        visual=Visual(
            adapter="matplotlib",
            template=template,
            params=example["params"],
            results_ref=ArtifactRef(name="result", sha256=artifact.sha256),
        ),
    )
    with core.connection() as conn:
        assert bind_visual_inputs(conn, core, project.id, scene, document) == scene
        # Source labels/units and requested row subset cannot be swapped beneath the
        # same already-owned canonical artifact, even when its bytes are legitimate.
        from menumotion_agent.adapters.priority_charts import column_roles

        numeric = column_roles(template, example["params"])[1][0]
        first = list(example["units"])[0]
        for replacement in (
            dataset.model_copy(update={"units": {**dataset.units, numeric: "wrong-unit"}}),
            dataset.model_copy(update={"evidence_label": "model_output"}),
            dataset.model_copy(
                update={
                    "source": dataset.source.model_copy(
                        update={"row_filter": RowFilter(column=first, values=["A"])}
                    )
                }
            ),
        ):
            document.evidence.items[-1] = replacement
            with pytest.raises(ValueError):
                bind_visual_inputs(conn, core, project.id, scene, document)
        document.evidence.items[-1] = dataset
        with pytest.raises(ValueError, match="canonical result"):
            bind_visual_inputs(conn, core, uuid4(), scene, document)
