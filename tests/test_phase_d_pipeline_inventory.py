"""Inventory reads explicit selections, verifies identities and caches bounded evidence."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from scripts.capability_pipeline.artifacts import ArtifactStore, artifact_payload
from scripts.capability_pipeline.contracts import ExtractionState, IdentityState
from scripts.capability_pipeline.inventory import (
    InventoryError,
    build_inventory,
    parse_handoff_selection,
    read_first_batch,
)
from scripts.capability_pipeline.state import StateStore

MANIFEST_HEADER = (
    "collection_id,domain,title,split,doi,repository_id,version,license,sha256,pdf_path,paper_url\n"
)
FIRST_HEADER = (
    "batch_id,collection_id,title,domain,pdf_path,pdf_sha256,"
    "phase_d_status,capability_focus,missing_inputs\n"
)


def _write_collection(tmp_path: Path) -> tuple[Path, str]:
    collection = tmp_path / "collection"
    (collection / "papers").mkdir(parents=True)
    (collection / "text" / "Physics").mkdir(parents=True)
    pdf = collection / "papers" / "source.pdf"
    pdf.write_bytes(b"%PDF-1.4 fixture\n")
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    (collection / "manifest.csv").write_text(
        MANIFEST_HEADER
        + (
            f"paper-b,Physics,Cached paper,development,10.1/fixture,repo-fixture,v1,CC0,"
            f"sha256:{digest},papers/source.pdf,https://example.org/fixture\n"
        ),
        encoding="utf-8",
    )
    (collection / "text" / "Physics" / "source.txt").write_text(
        "Introduction.\nData availability: the dataset is described here.\n"
        "Methods include calibration and units.\nConclusion.\n",
        encoding="utf-8",
    )
    (collection / "supporting_resources.csv").write_text(
        "paper_id,reference,kind,verification\npaper-b,repo-fixture,code,not checked\n",
        encoding="utf-8",
    )
    return collection, digest


def _write_selection_docs(tmp_path: Path, pdf_path: Path, digest: str) -> tuple[Path, Path]:
    handoff = tmp_path / "handoff.md"
    handoff.write_text(
        "| D2 ID | Collection ID | Domain | Theme | Paper | Capability target | Why | Use |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
        "| D2-01 | paper-b | Physics | Theme B | Cached paper | "
        "calibration and units | evidence | development |\n",
        encoding="utf-8",
    )
    first = tmp_path / "first.csv"
    first.write_text(
        FIRST_HEADER
        + (
            f"D1-01,paper-a,Original paper,Physics,{pdf_path},sha256:{'0' * 64},"
            "tracked,mesh and trajectory,source only\n"
        ),
        encoding="utf-8",
    )
    return handoff, first


def test_parse_selection_documents(tmp_path: Path) -> None:
    collection, digest = _write_collection(tmp_path)
    handoff, first = _write_selection_docs(tmp_path, collection / "missing.pdf", digest)
    second = parse_handoff_selection(handoff)
    assert len(second) == 1
    assert second[0].paper_id == "paper-b"
    assert second[0].batch == "batch-02"
    assert "calibration" in second[0].capability_focus
    initial = read_first_batch(first)
    assert len(initial) == 1
    assert initial[0].paper_id == "paper-a"
    assert initial[0].batch == "batch-01"


def test_parse_selection_rejects_duplicates(tmp_path: Path) -> None:
    handoff = tmp_path / "bad.md"
    handoff.write_text(
        "| D2 ID | Collection ID | Domain | Theme | Paper | Capability target | Why | Use |\n"
        "| D2-01 | paper-b | Physics | Theme | Paper | focus | why | use |\n"
        "| D2-02 | paper-b | Physics | Theme | Paper | focus | why | use |\n",
        encoding="utf-8",
    )
    with pytest.raises(InventoryError, match="Duplicate collection IDs"):
        parse_handoff_selection(handoff)


def test_build_inventory_records_verified_and_blocked_sources(tmp_path: Path) -> None:
    collection, _ = _write_collection(tmp_path)
    handoff, first = _write_selection_docs(tmp_path, collection / "missing.pdf", "unused")
    state = StateStore(tmp_path / "state.sqlite3")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    inventory = build_inventory(
        run_id="run-1",
        collection_dir=collection,
        handoff_path=handoff,
        first_batch_csv=first,
        state=state,
        artifacts=artifacts,
    )
    data: Any = inventory
    papers = {str(item["paper_id"]): item for item in data["papers"]}
    assert set(papers) == {"paper-a", "paper-b"}
    assert papers["paper-b"]["identity"] == str(IdentityState.VERIFIED)
    assert papers["paper-b"]["extraction"] == str(ExtractionState.EXTRACTED)
    assert papers["paper-a"]["identity"] == str(IdentityState.BLOCKED)
    assert data["counts"]["papers"] == 2
    assert data["counts"]["batch_01"] == 1
    assert data["counts"]["batch_02"] == 1
    assert data["counts"]["verified"] == 1
    assert data["counts"]["blocked"] >= 1
    assert len(data["evidence"]) == 1
    slice_path = Path(str(data["evidence"][0]["ref"]["path"]))
    slices = artifact_payload(slice_path)
    assert slices["parser_version"] == "pipeline-manifest-csv-v1"
    assert any("Data availability" in str(item["text"]) for item in slices["slices"])
    assert state.paper("run-1", "paper-b") is not None
    assert state.sources("run-1")


def test_parse_handoff_selection_supports_five_column_table(tmp_path: Path) -> None:
    path = tmp_path / "handoff.md"
    path.write_text(
        "| D2 ID | Collection ID | Domain | Paper | Capability target |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| D2-01 | paper-004 | AI | Segmentation-guided MRI reconstruction | image geometry |\n",
        encoding="utf-8",
    )
    selections = parse_handoff_selection(path)
    assert len(selections) == 1
    assert selections[0].paper_id == "paper-004"
    assert selections[0].capability_focus == "image geometry"
