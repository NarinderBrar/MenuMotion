"""Deterministic manifest inventory, identity checks and bounded evidence slices."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.capability_pipeline.artifacts import (
    ArtifactStore,
    artifact_payload,
    content_hash,
    file_sha256,
)
from scripts.capability_pipeline.contracts import (
    HOLDOUT_CONTAMINATED_ID,
    HOLDOUT_NOTE,
    PARSER_VERSION,
    EvidenceRef,
    ExtractionState,
    IdentityState,
    PaperRole,
)
from scripts.capability_pipeline.reviewed import RegisteredSource
from scripts.capability_pipeline.state import PaperRow, StateStore

MANIFEST_COLUMNS = {
    "collection_id",
    "domain",
    "title",
    "split",
    "doi",
    "repository_id",
    "version",
    "license",
    "sha256",
    "pdf_path",
    "paper_url",
}
FIRST_BATCH_COLUMNS = {
    "batch_id",
    "collection_id",
    "title",
    "domain",
    "pdf_path",
    "pdf_sha256",
    "phase_d_status",
    "capability_focus",
    "missing_inputs",
}
SLICE_KEYWORDS = (
    "data availability",
    "supplementary",
    "dataset",
    "repository",
    "figure",
    "method",
    "calibrat",
    "unit",
    "mesh",
    "trajectory",
    "waveform",
    "coordinate",
    "licen",
)


class InventoryError(RuntimeError):
    """A required inventory contract could not be satisfied."""


@dataclass(frozen=True)
class Selection:
    batch: str
    paper_id: str
    domain: str
    title: str
    capability_focus: str
    source_doc: str
    item_id: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "item_id": self.item_id,
            "batch": self.batch,
            "paper_id": self.paper_id,
            "domain": self.domain,
            "title": self.title,
            "capability_focus": self.capability_focus,
            "source_doc": self.source_doc,
        }


@dataclass(frozen=True)
class ManifestEntry:
    collection_id: str
    domain: str
    title: str
    split: str
    doi: str
    repository_id: str
    version: str
    license: str
    sha256: str
    pdf_path: str
    paper_url: str

    @classmethod
    def from_row(cls, row: dict[str, str]) -> ManifestEntry:
        missing = MANIFEST_COLUMNS - set(row)
        if missing:
            raise InventoryError(f"Manifest is missing columns: {sorted(missing)}")
        return cls(
            collection_id=row["collection_id"].strip(),
            domain=row["domain"].strip(),
            title=row["title"].strip(),
            split=row["split"].strip(),
            doi=row["doi"].strip(),
            repository_id=row["repository_id"].strip(),
            version=row["version"].strip(),
            license=row["license"].strip(),
            sha256=row["sha256"].strip().removeprefix("sha256:"),
            pdf_path=row["pdf_path"].strip(),
            paper_url=row["paper_url"].strip(),
        )


def parse_handoff_selection(path: Path) -> list[Selection]:
    """Read every explicit batch table (D2-xx, D3-xx, ...) from the handoff document."""
    if not path.is_file():
        raise InventoryError(f"Handoff document is unavailable: {path}")
    selections: list[Selection] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        match = re.fullmatch(r"D([2-9])-\d{2}", cells[0]) if len(cells) >= 5 else None
        if match is None:
            continue
        if set(cells[0]) <= {"-", ":"}:
            continue
        focus_index = 5 if len(cells) >= 6 else 4
        selections.append(
            Selection(
                batch=f"batch-{int(match.group(1)):02d}",
                paper_id=cells[1],
                domain=cells[2],
                title=cells[3],
                capability_focus=cells[focus_index],
                source_doc=str(path),
                item_id=cells[0],
            )
        )
    if not selections:
        raise InventoryError(f"No batch selection rows (D2-xx ...) found in {path}")
    ids = [item.paper_id for item in selections]
    if len(set(ids)) != len(ids):
        raise InventoryError("Duplicate collection IDs in the handoff selection")
    return selections


def read_first_batch(path: Path) -> list[Selection]:
    if not path.is_file():
        raise InventoryError(f"First-batch CSV is unavailable: {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or not FIRST_BATCH_COLUMNS <= set(rows[0]):
        raise InventoryError(f"First-batch CSV has an unexpected schema: {path}")
    return [
        Selection(
            batch="batch-01",
            paper_id=row["collection_id"].strip(),
            domain=row["domain"].strip(),
            title=row["title"].strip(),
            capability_focus=row["capability_focus"].strip(),
            source_doc=str(path),
            item_id=row["batch_id"].strip(),
        )
        for row in rows
    ]


def load_manifest(collection_dir: Path) -> dict[str, ManifestEntry]:
    path = collection_dir / "manifest.csv"
    if not path.is_file():
        raise InventoryError(f"Collection manifest is unavailable: {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    entries: dict[str, ManifestEntry] = {}
    for row in rows:
        entry = ManifestEntry.from_row(row)
        if entry.collection_id in entries:
            raise InventoryError(f"Duplicate collection ID in manifest: {entry.collection_id}")
        entries[entry.collection_id] = entry
    return entries


def supporting_resources(collection_dir: Path) -> dict[str, list[dict[str, str]]]:
    path = collection_dir / "supporting_resources.csv"
    result: dict[str, list[dict[str, str]]] = {}
    if not path.is_file():
        return result
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            paper_id = str(row.get("paper_id", "")).strip()
            if paper_id:
                result.setdefault(paper_id, []).append(
                    {key: str(value or "").strip() for key, value in row.items()}
                )
    return result


def _text_path(collection_dir: Path, entry: ManifestEntry) -> Path:
    stem = Path(entry.pdf_path).stem
    return collection_dir / "text" / entry.domain / f"{stem}.txt"


def _slice_text(text: str, focus: str, limit: int = 40) -> tuple[list[dict[str, Any]], int]:
    """Return bounded, line-addressed slices; never copy a whole paper into a prompt."""
    terms = set(SLICE_KEYWORDS)
    for word in re.findall(r"[a-z]{4,}", focus.lower()):
        terms.add(word)
    matches: list[dict[str, Any]] = []
    lines = text.splitlines()
    for number, line in enumerate(lines, start=1):
        lowered = line.lower()
        if any(term in lowered for term in terms):
            matches.append({"line": number, "text": line.strip()[:300]})
            if len(matches) >= limit:
                break
    return matches, len(lines)


def _role(entry: ManifestEntry | None, paper_id: str) -> PaperRole:
    if paper_id == HOLDOUT_CONTAMINATED_ID:
        return PaperRole.CONTAMINATED
    if entry is not None and entry.split.lower() in {"validation", "holdout"}:
        return PaperRole.VALIDATION
    return PaperRole.DEVELOPMENT


def _first_batch_row(path: Path, paper_id: str) -> dict[str, str] | None:
    if not path.is_file():
        return None
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("collection_id", "").strip() == paper_id:
                return {key: str(value or "") for key, value in row.items()}
    return None


def inventory_signature(payload: dict[str, Any]) -> str:
    """Hash only source-dependent identity fields for cache invalidation."""
    signature = [
        {
            "paper_id": item.get("paper_id"),
            "identity": item.get("identity"),
            "observed_sha256": item.get("observed_sha256"),
            "evidence_path": item.get("evidence_path"),
        }
        for item in payload.get("papers", [])
        if isinstance(item, dict)
    ]
    return content_hash(
        json.dumps(signature, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )


def paper_signature(paper: dict[str, Any], sources: list[dict[str, Any]]) -> str:
    """Hash one paper's source-dependent fields so a change invalidates only that paper."""
    material = {
        "paper_id": paper.get("paper_id"),
        "identity": paper.get("identity"),
        "expected_sha256": paper.get("expected_sha256"),
        "observed_sha256": paper.get("observed_sha256"),
        "evidence_path": paper.get("evidence_path"),
        "capability_focus": paper.get("capability_focus"),
        "role": paper.get("role"),
        "sources": sorted(
            (json.dumps(item, sort_keys=True) for item in sources),
        ),
    }
    return content_hash(json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def build_inventory(
    *,
    run_id: str,
    collection_dir: Path,
    handoff_path: Path,
    first_batch_csv: Path,
    state: StateStore,
    artifacts: ArtifactStore,
    registered_sources: list[RegisteredSource] | None = None,
) -> dict[str, Any]:
    """Import both batches, verify identity, and cache bounded evidence slices."""
    registered = registered_sources or []
    second = parse_handoff_selection(handoff_path)
    first = read_first_batch(first_batch_csv)
    manifest: dict[str, ManifestEntry] = {}
    manifest_available = collection_dir.is_dir()
    if manifest_available:
        manifest = load_manifest(collection_dir)
    resources = supporting_resources(collection_dir) if manifest_available else {}
    excluded = {item.paper_id for item in first}
    for item in second:
        if item.paper_id in excluded:
            raise InventoryError(f"Batch selection reuses first-batch paper {item.paper_id}")
    selections = first + second

    paper_records: list[dict[str, Any]] = []
    source_records: list[dict[str, Any]] = []
    evidence_records: list[dict[str, Any]] = []
    blocked: list[dict[str, str]] = []
    reused = 0
    extracted = 0

    for selection in selections:
        entry = manifest.get(selection.paper_id)
        is_original = selection.paper_id.startswith("original-")
        if not is_original and entry is None:
            pdf_path, expected, observed = "", "", ""
            identity = IdentityState.BLOCKED
            blocked.append(
                {
                    "paper_id": selection.paper_id,
                    "reason": "collection_id absent from manifest",
                    "batch": selection.batch,
                }
            )
        elif entry is not None:
            pdf_path = str(collection_dir / entry.pdf_path)
            expected = entry.sha256
            candidate = Path(pdf_path)
            if candidate.is_file():
                observed = file_sha256(candidate).removeprefix("sha256:")
                identity = (
                    IdentityState.VERIFIED if observed == expected else IdentityState.MISMATCH
                )
                if identity == IdentityState.MISMATCH:
                    blocked.append(
                        {
                            "paper_id": selection.paper_id,
                            "reason": "PDF hash differs from manifest",
                            "batch": selection.batch,
                        }
                    )
            else:
                observed = ""
                identity = IdentityState.UNAVAILABLE
                blocked.append(
                    {
                        "paper_id": selection.paper_id,
                        "reason": f"PDF unavailable: {pdf_path}",
                        "batch": selection.batch,
                    }
                )
        else:
            first_row = _first_batch_row(first_batch_csv, selection.paper_id) or {}
            pdf_path = str(first_row.get("pdf_path", ""))
            expected = str(first_row.get("pdf_sha256", "")).removeprefix("sha256:")
            candidate = Path(pdf_path) if pdf_path else Path("")
            if candidate.is_file() and expected:
                observed = file_sha256(candidate).removeprefix("sha256:")
                identity = (
                    IdentityState.VERIFIED if observed == expected else IdentityState.MISMATCH
                )
            else:
                observed = ""
                identity = IdentityState.UNAVAILABLE
                blocked.append(
                    {
                        "paper_id": selection.paper_id,
                        "reason": f"original PDF unavailable: {pdf_path or 'unknown'}",
                        "batch": selection.batch,
                    }
                )

        evidence: EvidenceRef | None = None
        extraction = ExtractionState.BLOCKED
        if entry is not None and identity == IdentityState.VERIFIED:
            text = _text_path(collection_dir, entry)
            if text.is_file():
                text_hash = file_sha256(text)
                slices, line_count = _slice_text(
                    text.read_text(encoding="utf-8", errors="replace"), selection.capability_focus
                )
                slice_payload: dict[str, Any] = {
                    "schema": "phase-d-pipeline/evidence-slice-v1",
                    "paper_id": selection.paper_id,
                    "parser_version": PARSER_VERSION,
                    "source_path": str(text),
                    "source_sha256": text_hash,
                    "line_count": line_count,
                    "selection_terms": sorted(
                        set(SLICE_KEYWORDS)
                        | set(re.findall(r"[a-z]{4,}", selection.capability_focus.lower()))
                    ),
                    "slices": slices,
                }
                record = artifacts.write("evidence-slice", slice_payload)
                prior = state.paper(run_id, selection.paper_id)
                if prior and prior.evidence_path == str(record.path):
                    reused += 1
                else:
                    extracted += 1
                evidence = EvidenceRef(
                    path=str(record.path),
                    sha256=record.sha256,
                    locator="slices[]",
                    description=f"bounded text slices from {text.name}",
                )
                extraction = ExtractionState.EXTRACTED
            else:
                blocked.append(
                    {
                        "paper_id": selection.paper_id,
                        "reason": f"native text unavailable: {text}",
                        "batch": selection.batch,
                    }
                )
        elif entry is None and identity == IdentityState.VERIFIED:
            blocked.append(
                {
                    "paper_id": selection.paper_id,
                    "reason": "original paper has no collection text; evidence slices unavailable",
                    "batch": selection.batch,
                }
            )
        elif identity != IdentityState.VERIFIED:
            blocked.append(
                {
                    "paper_id": selection.paper_id,
                    "reason": "evidence extraction requires verified PDF identity",
                    "batch": selection.batch,
                }
            )

        paper = PaperRow(
            run_id=run_id,
            paper_id=selection.paper_id,
            batch=selection.batch,
            collection_id=selection.paper_id,
            domain=entry.domain if entry else selection.domain,
            title=entry.title if entry else selection.title,
            pdf_path=pdf_path,
            expected_sha256=expected,
            observed_sha256=observed,
            role=str(_role(entry, selection.paper_id)),
            identity_status=identity,
            extraction_status=extraction,
            evidence_path=evidence.path if evidence else "",
        )
        state.upsert_paper(paper)
        paper_record = paper.as_dict()
        paper_record["capability_focus"] = selection.capability_focus
        paper_record["item_id"] = selection.item_id
        if entry is not None:
            paper_record["doi"] = entry.doi
            paper_record["paper_url"] = entry.paper_url
            paper_record["article_licence"] = entry.license
        paper_records.append(paper_record)

        source_id = f"{selection.paper_id}:manifest"
        source_payload: dict[str, Any] = {
            "source_id": source_id,
            "paper_id": selection.paper_id,
            "dataset_id": entry.repository_id if entry else "",
            "version": entry.version if entry else "",
            "license": entry.license if entry else "unknown",
            "url": entry.paper_url if entry else "",
            "doi": entry.doi if entry else "",
            "pdf_sha256": observed or expected,
            "format": "pdf",
            "calibration": "not_assessed",
            "availability": "local_pdf" if identity == IdentityState.VERIFIED else "unavailable",
            "provenance": selection.source_doc,
        }
        state.upsert_source(run_id, source_id, selection.paper_id, source_payload)
        source_records.append(source_payload)
        unique_leads: list[dict[str, str]] = []
        for resource in resources.get(selection.paper_id, []):
            # The collection lists some supplements several times; one lead each.
            if all(resource.get("reference") != item.get("reference") for item in unique_leads):
                unique_leads.append(resource)
        for index, resource in enumerate(unique_leads):
            lead_id = f"{selection.paper_id}:lead:{index}"
            lead: dict[str, Any] = {
                "source_id": lead_id,
                "paper_id": selection.paper_id,
                "reference": resource.get("reference", ""),
                "kind": resource.get("kind", ""),
                "verification": resource.get("verification", "not checked"),
                "availability": "lead_not_downloaded",
                "provenance": str(collection_dir / "supporting_resources.csv"),
            }
            state.upsert_source(run_id, lead_id, selection.paper_id, lead)
            source_records.append(lead)

        for registered_source in registered:
            if registered_source.paper_id != selection.paper_id:
                continue
            payload_source = registered_source.as_dict()
            state.upsert_source(
                run_id, registered_source.source_id, selection.paper_id, payload_source
            )
            source_records.append(payload_source)
            if registered_source.availability != "downloaded":
                blocked.append(
                    {
                        "paper_id": selection.paper_id,
                        "reason": (
                            f"registered source {registered_source.source_id} is "
                            f"{registered_source.availability}"
                        ),
                        "batch": selection.batch,
                    }
                )

        if evidence is not None:
            evidence_records.append(
                {
                    "paper_id": selection.paper_id,
                    "batch": selection.batch,
                    "ref": evidence.as_dict(),
                    "manifest_sha256": expected,
                }
            )

    payload: dict[str, Any] = {
        "schema": "phase-d-pipeline/inventory-v1",
        "run_id": run_id,
        "parser_version": PARSER_VERSION,
        "collection_dir": str(collection_dir),
        "collection_available": manifest_available,
        "selection_sources": [str(handoff_path), str(first_batch_csv)],
        "papers": paper_records,
        "sources": source_records,
        "evidence": evidence_records,
        "blocked": blocked,
        "counts": {
            "papers": len(paper_records),
            "batch_01": sum(1 for p in paper_records if p["batch"] == "batch-01"),
            **{
                batch.replace("-", "_"): sum(1 for p in paper_records if p["batch"] == batch)
                for batch in sorted({str(p["batch"]) for p in paper_records} - {"batch-01"})
            },
            "verified": sum(
                1 for p in paper_records if p["identity"] == str(IdentityState.VERIFIED)
            ),
            "blocked": len(blocked),
            "evidence_reused": reused,
            "evidence_extracted": extracted,
            "excluded_from_batch_02": sorted(excluded),
        },
        "holdout_notes": (
            [HOLDOUT_NOTE]
            if any(p["paper_id"] == HOLDOUT_CONTAMINATED_ID for p in paper_records)
            else []
        ),
    }
    record = artifacts.write("inventory", payload)
    state.event(
        run_id,
        "inventory",
        {"artifact": str(record.path), "sha256": record.sha256, "blocked": len(blocked)},
    )
    result: dict[str, Any] = artifact_payload(record.path)
    result["artifact_path"] = str(record.path)
    result["artifact_sha256"] = record.sha256
    return result
