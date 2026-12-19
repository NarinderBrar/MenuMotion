"""Fake assessments require evidence, cache deterministically and never review."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from scripts.capability_pipeline.artifacts import ArtifactStore, artifact_payload
from scripts.capability_pipeline.assessment import assess_batch
from scripts.capability_pipeline.contracts import (
    AssessmentOutcome,
    ExtractionState,
    IdentityState,
    ReviewState,
)
from scripts.capability_pipeline.state import PaperRow, StateStore

CATALOG: dict[str, object] = {
    "schema": "phase-d-pipeline/catalog-v1",
    "available": True,
    "digest": "sha256:catalog",
    "catalog_version": "test-v1",
    "templates": [
        {
            "name": "native_microscopy@1",
            "status": "implemented",
            "properties": ["source_path"],
            "required": ["source_path"],
            "additionalProperties": False,
        }
    ],
}


def _rules(path: Path) -> Path:
    path.write_text(
        """
{
  "version": "capability-rules-v1",
  "rules": [
    {
      "gap_key": "calibration_and_units",
      "keywords": ["calibration", "units"],
      "templates": ["native_microscopy@1"],
      "required_params": ["source_path"],
      "supported": "bounded source presentation with declared units",
      "unsupported": "inferred numeric measurement",
      "missing_input_hint": ""
    }
  ]
}
""",
        encoding="utf-8",
    )
    return path


def _inventory(observed: str = "sha256:pdf") -> dict[str, object]:
    return {
        "schema": "phase-d-pipeline/inventory-v1",
        "papers": [
            {
                "paper_id": "paper-b",
                "batch": "batch-02",
                "domain": "Physics",
                "title": "A calibration study with units",
                "capability_focus": "calibration and units",
                "role": "development",
                "identity": str(IdentityState.VERIFIED),
                "extraction": str(ExtractionState.EXTRACTED),
                "observed_sha256": observed,
                "evidence_path": "sha256:evidence",
            }
        ],
        "evidence": [
            {
                "paper_id": "paper-b",
                "ref": {
                    "path": "/tmp/slices.json",
                    "sha256": "sha256:evidence",
                    "locator": "slices[]",
                    "description": "bounded slices",
                },
            }
        ],
    }


def test_assessment_cache_and_staleness(tmp_path: Path) -> None:
    rules_path = _rules(tmp_path / "rules.json")
    artifacts = ArtifactStore(tmp_path / "artifacts")
    state = StateStore(tmp_path / "state.sqlite3")
    state.upsert_paper(
        PaperRow(
            run_id="run-1",
            paper_id="paper-b",
            batch="batch-02",
            collection_id="paper-b",
            domain="Physics",
            title="A calibration study with units",
            pdf_path="",
            expected_sha256="",
            observed_sha256="",
            role="development",
            identity_status=IdentityState.VERIFIED,
            extraction_status=ExtractionState.EXTRACTED,
        )
    )
    first = assess_batch(
        run_id="run-1",
        inventory=_inventory(),
        catalog=CATALOG,
        rules_path=rules_path,
        artifacts=artifacts,
        state=state,
    )
    first_data: Any = first
    assert first_data["created"] == 1
    assert first_data["reused"] == 0
    assert first_data["counts"] == {str(AssessmentOutcome.COVERED_BY_EXISTING): 1}
    saved = artifact_payload(Path(str(state.assessment_records("run-1")[0]["payload_path"])))
    assert saved["outcome"] == str(AssessmentOutcome.COVERED_BY_EXISTING)
    assert saved["review_state"] == str(ReviewState.PENDING)
    assert len(saved["evidence_refs"]) == 1

    second = assess_batch(
        run_id="run-1",
        inventory=_inventory(),
        catalog=CATALOG,
        rules_path=rules_path,
        artifacts=artifacts,
        state=state,
    )
    assert second["reused"] == 1
    assert second["created"] == 0

    changed = assess_batch(
        run_id="run-1",
        inventory=_inventory("sha256:pdf-v2"),
        catalog=CATALOG,
        rules_path=rules_path,
        artifacts=artifacts,
        state=state,
    )
    assert changed["created"] == 1
    paper = state.paper("run-1", "paper-b")
    assert paper is not None
    assert paper.assessment_status == AssessmentOutcome.COVERED_BY_EXISTING
    assert len(state.assessment_records("run-1")) == 2
