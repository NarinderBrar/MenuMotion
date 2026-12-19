"""Reviewed inputs kept in the repository: registered sources and agent assessments.

Both are reviewable JSON files rather than database rows, so a human can read,
diff and correct them. Neither creates acceptance: a registered source records
what was downloaded and from where, and a reviewed assessment is still a
proposal pending human review.

Registered sources point at local copies (normally under ``.cache/``, which git
ignores). The local file's SHA-256 is checked on every inventory, so a missing or
altered copy is reported as unavailable instead of being trusted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.capability_pipeline.artifacts import content_hash, file_sha256
from scripts.capability_pipeline.contracts import AssessmentOutcome

SOURCES_SCHEMA = "phase-d-pipeline/registered-sources-v1"
REVIEWED_ASSESSMENT_SCHEMA = "phase-d-pipeline/reviewed-assessment-v1"
SOURCE_REQUIRED_FIELDS = (
    "source_id",
    "paper_id",
    "kind",
    "format",
    "local_path",
    "sha256",
    "url",
    "version",
    "licence",
    "provenance",
)
OUTCOMES = {
    str(AssessmentOutcome.GAP_PROPOSED),
    str(AssessmentOutcome.COVERED_BY_EXISTING),
    str(AssessmentOutcome.BLOCKED_MISSING_INPUT),
    str(AssessmentOutcome.UNSUPPORTED),
}


class ReviewedInputError(ValueError):
    """A reviewed input file violates its contract."""


@dataclass(frozen=True)
class RegisteredSource:
    record: dict[str, Any]
    availability: str
    observed_sha256: str

    @property
    def source_id(self) -> str:
        return str(self.record["source_id"])

    @property
    def paper_id(self) -> str:
        return str(self.record["paper_id"])

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.record,
            "availability": self.availability,
            "observed_sha256": self.observed_sha256,
        }


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReviewedInputError(f"Unreadable reviewed input {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ReviewedInputError(f"Reviewed input is not an object: {path}")
    return data


def load_registered_sources(path: Path, repo_root: Path) -> list[RegisteredSource]:
    """Load and hash-check registered sources; an absent manifest means none."""
    if not path.is_file():
        return []
    data = _load_json(path)
    if data.get("schema") != SOURCES_SCHEMA:
        raise ReviewedInputError(f"Unsupported sources schema in {path}")
    raw = data.get("sources")
    if not isinstance(raw, list):
        raise ReviewedInputError(f"Sources manifest has no source list: {path}")
    seen: set[str] = set()
    result: list[RegisteredSource] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ReviewedInputError(f"Source entry is not an object in {path}")
        missing = [key for key in SOURCE_REQUIRED_FIELDS if not str(item.get(key, "")).strip()]
        if missing:
            raise ReviewedInputError(
                f"Source {item.get('source_id', '?')} lacks fields: {', '.join(missing)}"
            )
        source_id = str(item["source_id"])
        if source_id in seen:
            raise ReviewedInputError(f"Duplicate source_id {source_id} in {path}")
        seen.add(source_id)
        local = Path(str(item["local_path"]))
        if local.is_absolute() or ".." in local.parts:
            raise ReviewedInputError(f"Source {source_id} local_path must be repo-relative")
        expected = str(item["sha256"]).removeprefix("sha256:")
        target = repo_root / local
        if not target.is_file():
            result.append(RegisteredSource(dict(item), "unavailable_locally", ""))
            continue
        observed = file_sha256(target).removeprefix("sha256:")
        availability = "downloaded" if observed == expected else "hash_mismatch"
        result.append(RegisteredSource(dict(item), availability, observed))
    return result


def _evidence_refs(
    raw: object, *, collection_dir: Path, sources: dict[str, RegisteredSource], paper_id: str
) -> tuple[list[dict[str, str]], list[str]]:
    """Resolve evidence; return refs plus problems (stale text, unknown sources)."""
    refs: list[dict[str, str]] = []
    problems: list[str] = []
    if not isinstance(raw, list) or not raw:
        raise ReviewedInputError(f"{paper_id}: a reviewed assessment needs evidence references")
    for item in raw:
        if not isinstance(item, dict):
            raise ReviewedInputError(f"{paper_id}: evidence entry is not an object")
        kind = str(item.get("kind", ""))
        locator = str(item.get("locator", "")).strip()
        description = str(item.get("description", "")).strip()
        if not locator or not description:
            raise ReviewedInputError(f"{paper_id}: evidence needs a locator and description")
        if kind == "text":
            relative = Path(str(item.get("path", "")))
            if relative.is_absolute() or ".." in relative.parts:
                raise ReviewedInputError(
                    f"{paper_id}: text evidence path must be collection-relative"
                )
            target = collection_dir / relative
            expected = "sha256:" + str(item.get("sha256", "")).removeprefix("sha256:")
            observed = file_sha256(target) if target.is_file() else ""
            if observed != expected:
                problems.append(f"text evidence changed or unavailable: {relative}")
            refs.append(
                {
                    "path": str(target),
                    "sha256": expected,
                    "locator": locator,
                    "description": description,
                }
            )
        elif kind == "source":
            source_id = str(item.get("source_id", ""))
            source = sources.get(source_id)
            if source is None:
                raise ReviewedInputError(f"{paper_id}: evidence names unknown source {source_id}")
            if source.availability != "downloaded":
                problems.append(f"source {source_id} is {source.availability}")
            refs.append(
                {
                    "path": str(source.record["local_path"]),
                    "sha256": "sha256:" + str(source.record["sha256"]).removeprefix("sha256:"),
                    "locator": locator,
                    "description": description,
                }
            )
        elif kind == "pdf_render":
            refs.append(
                {
                    "path": str(item.get("path", "")),
                    "sha256": "sha256:" + str(item.get("sha256", "")).removeprefix("sha256:"),
                    "locator": locator,
                    "description": description,
                }
            )
        else:
            raise ReviewedInputError(f"{paper_id}: unsupported evidence kind {kind!r}")
    return refs, problems


def load_reviewed_assessment(
    path: Path,
    *,
    paper_id: str,
    collection_dir: Path,
    sources: list[RegisteredSource],
    template_names: set[str],
) -> dict[str, Any]:
    """Validate a reviewed assessment and return a proposal payload (still pending review).

    Stale evidence or a required source that is not downloaded downgrades the
    outcome instead of being trusted: the file records a judgement made against
    specific inputs, and those inputs must still be the ones on disk.
    """
    data = _load_json(path)
    if data.get("schema") != REVIEWED_ASSESSMENT_SCHEMA:
        raise ReviewedInputError(f"Unsupported reviewed assessment schema in {path}")
    if data.get("paper_id") != paper_id:
        raise ReviewedInputError(f"{path} is for {data.get('paper_id')}, expected {paper_id}")
    outcome = str(data.get("outcome", ""))
    if outcome not in OUTCOMES:
        raise ReviewedInputError(f"{paper_id}: unsupported outcome {outcome!r}")
    by_id = {source.source_id: source for source in sources if source.paper_id == paper_id}
    refs, problems = _evidence_refs(
        data.get("evidence"), collection_dir=collection_dir, sources=by_id, paper_id=paper_id
    )

    supported: list[dict[str, Any]] = []
    for need in data.get("supported_needs", []) or []:
        if not isinstance(need, dict) or need.get("template") not in template_names:
            raise ReviewedInputError(
                f"{paper_id}: supported need names a template absent from the catalog: "
                f"{need.get('template') if isinstance(need, dict) else need!r}"
            )
        supported.append(dict(need))

    gaps: list[dict[str, Any]] = []
    missing = [str(item) for item in data.get("missing_inputs", []) or []]
    for gap in data.get("gaps", []) or []:
        if not isinstance(gap, dict) or not str(gap.get("gap_key", "")).strip():
            raise ReviewedInputError(f"{paper_id}: every gap needs a gap_key")
        entry = dict(gap)
        gap_missing = [str(item) for item in gap.get("missing_inputs", []) or []]
        for source_id in gap.get("required_sources", []) or []:
            source = by_id.get(str(source_id))
            if source is None:
                raise ReviewedInputError(f"{paper_id}: gap requires unknown source {source_id}")
            if source.availability != "downloaded":
                gap_missing.append(f"registered source {source_id} is {source.availability}")
        entry["missing_inputs"] = gap_missing
        entry["evidence_refs"] = refs
        gaps.append(entry)
        missing.extend(gap_missing)

    if outcome == str(AssessmentOutcome.GAP_PROPOSED) and not gaps:
        raise ReviewedInputError(f"{paper_id}: gap_proposed needs at least one gap")
    if outcome == str(AssessmentOutcome.COVERED_BY_EXISTING) and not supported:
        raise ReviewedInputError(f"{paper_id}: covered_by_existing needs a supported template")
    if outcome == str(AssessmentOutcome.BLOCKED_MISSING_INPUT) and not missing:
        raise ReviewedInputError(f"{paper_id}: blocked_missing_input needs missing inputs")

    assumptions = [
        "Reviewed agent assessment; a proposal pending human scientific review.",
        *[str(item) for item in data.get("assumptions", []) or []],
    ]
    effective = outcome
    if problems:
        effective = str(AssessmentOutcome.STALE)
        assumptions.extend(f"Downgraded to stale: {problem}" for problem in problems)
    elif missing and outcome == str(AssessmentOutcome.GAP_PROPOSED):
        effective = str(AssessmentOutcome.BLOCKED_MISSING_INPUT)
        assumptions.append("Downgraded to blocked: a required input is not available.")

    return {
        "paper_id": paper_id,
        "outcome": effective,
        "declared_outcome": outcome,
        "evidence_refs": refs,
        "supported_needs": supported,
        "gaps": gaps,
        "missing_inputs": sorted(set(missing)),
        "assumptions": assumptions,
        "claims": data.get("claims", []),
        "candidate_visuals": data.get("candidate_visuals", []),
        "blockers": data.get("blockers", []),
        "fallback": data.get("fallback", ""),
        "unsupported": data.get("unsupported", []),
        "extraction_corrections": data.get("extraction_corrections", []),
        "assessor": str(data.get("assessor", "")),
        "assessed_at": str(data.get("assessed_at", "")),
        "review_state": "pending",
        "provider": "reviewed-agent",
        "source_file": str(path),
        "source_file_sha256": content_hash(path.read_bytes()),
    }
