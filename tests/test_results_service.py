"""Owned result persistence with a stateful in-memory SQL/object store fake."""

import hashlib
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api.projects import ProjectConflict
from menumotion_api.results import service
from menumotion_api.results.npz import BUILDER_VERSION
from test_results import ROWS, dataset

from menumotion_specs.models import EvidencePack


def test_service_idempotent_private_artifact_and_no_rebuild(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = dataset()
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    cache: dict[str, Any] = {}
    artifact: dict[str, Any] = {}

    def execute(sql: str, params: tuple[Any, ...]) -> MagicMock:
        row = None
        if sql.startswith("SELECT sha256"):
            row = cache or None
        elif sql.startswith("SELECT id,producer"):
            row = artifact or None
        elif sql.startswith("INSERT INTO artifacts"):
            artifact.update(id=params[0], producer=BUILDER_VERSION, classification="private")
        elif sql.startswith("INSERT INTO canonical_results"):
            cache.update(sha256=params[4], metadata=params[5].obj)
        else:
            raise AssertionError(sql)
        cursor = MagicMock()
        cursor.fetchone.return_value = row
        return cursor

    conn.execute.side_effect = execute
    monkeypatch.setattr(
        service, "result_inputs", lambda *args: {"pack": EvidencePack(items=[data])}
    )
    reader = MagicMock(return_value=ROWS)
    monkeypatch.setattr(service, "frozen_rows", lambda *args: reader)
    project_id, owner_id, pack_id = uuid4(), uuid4(), uuid4()
    first = service.resolve_results(project_id, owner_id, pack_id, store)
    second = service.resolve_results(project_id, owner_id, pack_id, store)
    assert first == second
    reader.assert_called_once_with(data.id)
    store.store.put_object.assert_called_once()
    raw = store.store.put_object.call_args.args[2].getvalue()
    assert first[data.id].sha256 == "sha256:" + hashlib.sha256(raw).hexdigest()
    assert first[data.id].visibility == "private"
    assert store.lock_project.call_count == 2
    data.units["time"] = "ms"
    with pytest.raises(ProjectConflict, match="units differ"):
        service.resolve_results(project_id, owner_id, pack_id, store)


@pytest.mark.parametrize("failure", ["checksum", "missing", "oversize", "ragged"])
def test_verified_frozen_bytes_required(failure: str, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = b"time,label\n0,one\n" if failure != "ragged" else b"time,label\n0,one,extra\n"
    data = dataset()
    data.source.dataset_hash = "sha256:" + hashlib.sha256(raw).hexdigest()
    inputs = {
        "pack": EvidencePack(items=[data]),
        "sources": [{"sha256": data.source.dataset_hash, "source_id": str(uuid4())}],
        "intake": {"snapshot_id": uuid4()},
    }
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value

    def execute(sql: str, params: tuple[Any, ...]) -> MagicMock:
        cursor = MagicMock()
        cursor.fetchone.return_value = (
            None
            if "canonical_results" in sql or failure == "missing"
            else {
                "sha256": data.source.dataset_hash,
                "object_key": "frozen.csv",
                "size_bytes": 33 * 1024 * 1024 if failure == "oversize" else len(raw),
            }
        )
        return cursor

    conn.execute.side_effect = execute
    store.store.get_object.return_value.read.return_value = (
        b"tampered" if failure == "checksum" else raw
    )
    monkeypatch.setattr(service, "result_inputs", lambda *args: inputs)
    with pytest.raises(ProjectConflict):
        service.resolve_results(uuid4(), uuid4(), uuid4(), store)
    store.store.put_object.assert_not_called()


def test_artifact_download_checks_identity_and_closes_stream() -> None:
    store = MagicMock()
    conn = store.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = {"object_key": "result", "size_bytes": 4}
    store.store.get_object.return_value.read.return_value = b"bad!"
    with pytest.raises(ProjectConflict):
        service.read_artifact(uuid4(), uuid4(), "sha256:" + "0" * 64, store)
    store.store.get_object.return_value.close.assert_called_once()
    store.store.get_object.return_value.release_conn.assert_called_once()


@pytest.mark.parametrize("failure", [None, "not-ready", "approved", "intake", "profile", "path"])
def test_frozen_pack_source_identity_checks(failure: str | None) -> None:
    data = dataset()
    file = {
        "sha256": data.source.dataset_hash,
        "profile_id": str(uuid4()),
        "source_id": str(uuid4()),
        "path": "data.csv",
    }
    document = {
        "planning_ready": failure != "not-ready",
        "approved": failure == "approved",
        "intake_hash": "frozen",
        "pack": EvidencePack(items=[data]).model_dump(mode="json"),
    }
    intake = {
        "content_hash": "changed" if failure == "intake" else "frozen",
        "snapshot_id": uuid4(),
        "document": {"report": {"ready": True, "files": [file]}},
    }
    source = {
        "sha256": file["sha256"],
        "source_sha256": "changed" if failure == "profile" else file["sha256"],
        "metadata": {"path": "changed" if failure == "path" else file["path"]},
        "report": {},
    }
    conn = MagicMock()
    cursors = []
    for row in ({"document": document, "intake_id": uuid4()}, intake, source):
        cursor = MagicMock()
        cursor.fetchone.return_value = row
        cursors.append(cursor)
    conn.execute.side_effect = cursors
    if failure:
        with pytest.raises(ProjectConflict):
            service.result_inputs(conn, uuid4(), uuid4())
    else:
        result = service.result_inputs(conn, uuid4(), uuid4())
        assert result["pack"].items == [data]
        assert result["sources"][0]["sha256"] == data.source.dataset_hash
