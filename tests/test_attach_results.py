"""Task 4.5 finish: attaching canonical results and ingested PNG figure inputs."""

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from menumotion_api.render_jobs import resolve_inputs
from menumotion_api.results.attach import attach_storyboard
from menumotion_api.revision_rules import checked_document
from menumotion_pipeline.queue import JobConflict
from scripts.check_local_revisions import fixture_document

from menumotion_specs.models import ArtifactRef

SHA = "sha256:" + "a" * 64


def chart_document() -> dict[str, Any]:
    document = checked_document(fixture_document(uuid4())).model_dump(mode="json")
    scene = document["storyboard"]["scenes"][0]
    scene["visual"]["params"]["dataset_id"] = "ds-speed"
    scene["visual"]["results_ref"] = None
    return document


def test_attach_binds_only_unbound_chart_scenes_and_reports_them() -> None:
    document = chart_document()
    ref = ArtifactRef(name="ds-speed", sha256=SHA)
    storyboard, changed = attach_storyboard(document, {"ds-speed": ref})
    scene_id = document["storyboard"]["scenes"][0]["id"]
    assert changed == [scene_id]
    assert storyboard["scenes"][0]["visual"]["results_ref"]["sha256"] == SHA
    assert document["storyboard"]["scenes"][0]["visual"]["results_ref"] is None  # copy
    bound = {**document, "storyboard": storyboard}
    assert attach_storyboard(bound, {"ds-speed": ref})[1] == []
    assert attach_storyboard(document, {})[1] == []


class Connection:
    def __init__(self, rows: list[dict[str, Any] | None]):
        self.rows = rows
        self.calls: list[tuple[str, object]] = []

    def execute(self, sql: str, params: object) -> "Connection":
        self.calls.append((sql, params))
        return self

    def fetchone(self) -> dict[str, Any] | None:
        return self.rows.pop(0)


def figure_chunk(artifact_id: str) -> Any:
    spec = SimpleNamespace(
        adapter="manim",
        inputs=[SimpleNamespace(name="figure", sha256=SHA)],
        params={"figure_id": artifact_id},
    )
    return SimpleNamespace(spec=spec)


def test_ingested_png_figure_uses_its_validated_source_type() -> None:
    artifact = str(uuid4())
    original = {
        "object_key": "k",
        "mime": "application/octet-stream",
        "size_bytes": 100,
        "producer": "safe-ingest-v1",
    }
    conn = Connection([dict(original), {"mime": "image/png"}])
    sources = resolve_inputs(conn, uuid4(), figure_chunk(artifact))
    assert sources[0]["mime"] == "image/png" and "producer" not in sources[0]
    assert "source_items" in conn.calls[1][0]
    # A non-PNG source, an unknown producer or a missing source item stays rejected.
    cases: list[list[dict[str, Any] | None]] = [
        [dict(original), {"mime": "image/jpeg"}],
        [dict(original), None],
        [{**original, "producer": "someone-else"}],
    ]
    for rows in cases:
        with pytest.raises(JobConflict):
            resolve_inputs(Connection(rows), uuid4(), figure_chunk(artifact))
