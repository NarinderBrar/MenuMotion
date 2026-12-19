"""Structured assessment proposals with mandatory evidence references.

Assessments are proposals only. They never set review state, and a deterministic
rule match is never presented as a scientific conclusion.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from scripts.capability_pipeline.artifacts import (
    ArtifactStore,
    canonical_json,
    content_hash,
)
from scripts.capability_pipeline.catalog import catalog_index, load_rules, template_constraints
from scripts.capability_pipeline.contracts import (
    ASSESSMENT_SCHEMA,
    CAPABILITY_RULES_VERSION,
    HOLDOUT_NOTE,
    AssessmentOutcome,
    AssessmentProposal,
    EvidenceRef,
    ExtractionState,
    IdentityState,
    ReviewState,
)
from scripts.capability_pipeline.inventory import inventory_signature, paper_signature
from scripts.capability_pipeline.reviewed import RegisteredSource, load_reviewed_assessment
from scripts.capability_pipeline.state import StateStore

PROVIDER_ID = "deterministic-fake"
PROMPT_ID = "capability-rules-v1"


@dataclass(frozen=True)
class AssessmentRequest:
    paper: dict[str, Any]
    evidence_refs: tuple[EvidenceRef, ...]
    sources: tuple[dict[str, Any], ...]
    catalog: dict[str, Any]
    rules: dict[str, Any]

    def cache_key(self) -> str:
        """Depends only on this paper's inputs, so one source change stays local."""
        material = {
            "schema": ASSESSMENT_SCHEMA,
            "provider": PROVIDER_ID,
            "prompt": PROMPT_ID,
            "rules_version": self.rules.get("version", CAPABILITY_RULES_VERSION),
            "rules_sha256": content_hash(canonical_json(self.rules)),
            "catalog_digest": self.catalog.get("digest", "unavailable"),
            "paper_signature": paper_signature(self.paper, list(self.sources)),
            "paper_id": self.paper.get("paper_id", ""),
            "evidence": [item.as_dict() for item in self.evidence_refs],
            "identity": self.paper.get("identity", ""),
            "extraction": self.paper.get("extraction", ""),
        }
        return content_hash(canonical_json(material))


class AssessmentProvider(Protocol):
    provider_id: str
    prompt_id: str

    def assess(self, request: AssessmentRequest) -> AssessmentProposal: ...


class DeterministicAssessmentProvider:
    """Fake provider: transparent rule matching against real catalog constraints."""

    provider_id = PROVIDER_ID
    prompt_id = PROMPT_ID

    def assess(self, request: AssessmentRequest) -> AssessmentProposal:
        paper_id = str(request.paper.get("paper_id", ""))
        batch = str(request.paper.get("batch", ""))
        assumptions = [
            "Heuristic keyword matching against frozen capability rules; "
            "not a scientific assessment.",
            "Every finding remains pending review and is based only on cached evidence slices.",
        ]
        if request.paper.get("role") == "development_contaminated":
            assumptions.append(HOLDOUT_NOTE)
        base = AssessmentProposal(
            paper_id=paper_id,
            batch=batch,
            outcome=AssessmentOutcome.BLOCKED_MISSING_INPUT,
            evidence_refs=list(request.evidence_refs),
            assumptions=assumptions,
            provider=self.provider_id,
        )
        if not request.evidence_refs:
            return base
        if request.paper.get("identity") != str(IdentityState.VERIFIED):
            base.assumptions.append("PDF identity is not verified; no scientific claim is made.")
            return base
        if request.paper.get("extraction") != str(ExtractionState.EXTRACTED):
            base.assumptions.append(
                "Native text extraction is unavailable; no scientific claim is made."
            )
            return base
        if not request.catalog.get("available"):
            base.outcome = AssessmentOutcome.UNSUPPORTED
            base.assumptions.append(
                "Capability catalog is unavailable; coverage cannot be claimed."
            )
            return base

        focus = " ".join(
            str(request.paper.get(key, "")).lower() for key in ("title", "capability_focus")
        )
        rules = request.rules.get("rules", [])
        scored: list[tuple[int, dict[str, Any]]] = []
        for item in rules:
            if not isinstance(item, dict):
                continue
            keywords = [str(word).lower() for word in item.get("keywords", [])]
            score = sum(1 for word in set(keywords) if word and word in focus)
            if score:
                scored.append((score, item))
        if not scored:
            base.outcome = AssessmentOutcome.UNSUPPORTED
            base.assumptions.append("No frozen capability rule matches this request.")
            return base
        scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("gap_key", ""))))
        rule = scored[0][1]
        gap_key = str(rule.get("gap_key", "unclassified_need"))
        index = catalog_index(request.catalog)
        supported: list[dict[str, Any]] = []
        gaps: list[dict[str, Any]] = []
        constraint_problems: list[str] = []
        template_names = [str(name) for name in rule.get("templates", [])]
        required = [str(item) for item in rule.get("required_params", [])]
        for name in template_names:
            valid, problems = template_constraints(index, name, required)
            if valid:
                supported.append(
                    {
                        "template": name,
                        "constraints": {
                            "required": index[name].get("required"),
                            "closed_schema": True,
                            "status": index[name].get("status"),
                        },
                        "evidence_refs": [item.as_dict() for item in request.evidence_refs],
                        "supported": str(rule.get("supported", "")),
                    }
                )
            else:
                constraint_problems.extend(problems)
        if constraint_problems:
            gaps.append(
                {
                    "gap_key": gap_key,
                    "reason": "catalog constraint mismatch",
                    "problems": constraint_problems,
                    "supported": str(rule.get("supported", "")),
                    "unsupported": str(rule.get("unsupported", "")),
                    "evidence_refs": [item.as_dict() for item in request.evidence_refs],
                }
            )
        elif not template_names:
            gaps.append(
                {
                    "gap_key": gap_key,
                    "reason": "no implemented template satisfies the constrained request",
                    "supported": str(rule.get("supported", "")),
                    "unsupported": str(rule.get("unsupported", "")),
                    "evidence_refs": [item.as_dict() for item in request.evidence_refs],
                }
            )

        missing = _missing_inputs(rule, request.sources)
        if missing:
            base.outcome = AssessmentOutcome.BLOCKED_MISSING_INPUT
        elif supported and not constraint_problems:
            base.outcome = AssessmentOutcome.COVERED_BY_EXISTING
        else:
            base.outcome = AssessmentOutcome.GAP_PROPOSED
        return AssessmentProposal(
            paper_id=paper_id,
            batch=batch,
            outcome=base.outcome,
            evidence_refs=list(request.evidence_refs),
            supported_needs=supported,
            gaps=gaps,
            missing_inputs=missing,
            assumptions=base.assumptions,
            review_state=ReviewState.PENDING,
            provider=self.provider_id,
        )


def _missing_inputs(rule: dict[str, Any], sources: tuple[dict[str, Any], ...]) -> list[str]:
    hint = str(rule.get("missing_input_hint", "")).strip()
    if not hint:
        return []
    downloaded = [
        source
        for source in sources
        if source.get("availability") in {"local", "downloaded", "verified"}
        and source.get("format") != "pdf"
    ]
    if downloaded:
        return []
    return [hint]


def assess_batch(
    *,
    run_id: str,
    inventory: dict[str, Any],
    catalog: dict[str, Any],
    rules_path: Path,
    artifacts: ArtifactStore,
    state: StateStore,
    provider: AssessmentProvider | None = None,
    reviewed_files: dict[str, Path] | None = None,
    collection_dir: Path | None = None,
    registered_sources: list[RegisteredSource] | None = None,
) -> dict[str, Any]:
    """Assess every inventoried paper, reusing cached decisions with the same inputs.

    A reviewed assessment file (``reviewed_files[paper_id]``) replaces the
    deterministic placeholder for that paper; it is validated against the current
    evidence and registered sources, and stays pending human review.
    """
    provider = provider or DeterministicAssessmentProvider()
    registered = registered_sources or []
    template_names = set(catalog_index(catalog))
    rules = load_rules(rules_path)
    signature = inventory_signature(inventory)
    evidence_by_paper: dict[str, list[EvidenceRef]] = {}
    for item in inventory.get("evidence", []):
        if not isinstance(item, dict):
            continue
        raw = item.get("ref")
        if isinstance(raw, dict):
            evidence_by_paper.setdefault(str(item.get("paper_id", "")), []).append(
                EvidenceRef(
                    path=str(raw.get("path", "")),
                    sha256=str(raw.get("sha256", "")),
                    locator=str(raw.get("locator", "")),
                    description=str(raw.get("description", "")),
                )
            )
    sources_by_paper: dict[str, list[dict[str, Any]]] = {}
    for source in state.sources(run_id):
        sources_by_paper.setdefault(str(source.get("paper_id", "")), []).append(source)

    previous_keys: dict[str, set[str]] = {}
    for prior_record in state.assessment_records(run_id):
        previous_keys.setdefault(prior_record["paper_id"], set()).add(prior_record["cache_key"])
    rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    reused = 0
    created = 0
    for paper in inventory.get("papers", []):
        if not isinstance(paper, dict):
            continue
        paper_id = str(paper.get("paper_id", ""))
        request = AssessmentRequest(
            paper=paper,
            evidence_refs=tuple(evidence_by_paper.get(paper_id, [])),
            sources=tuple(sources_by_paper.get(paper_id, [])),
            catalog=catalog,
            rules=rules,
        )
        reviewed_path = (reviewed_files or {}).get(paper_id)
        reviewed_file = reviewed_path if reviewed_path and reviewed_path.is_file() else None
        key = request.cache_key()
        if reviewed_file is not None:
            key = content_hash(
                canonical_json(
                    {
                        "base": key,
                        "reviewed": content_hash(reviewed_file.read_bytes()),
                        "registered": sorted(
                            (item.source_id, item.availability, item.observed_sha256)
                            for item in registered
                            if item.paper_id == paper_id
                        ),
                    }
                )
            )
        prior = previous_keys.get(paper_id, set())
        if prior and key not in prior:
            state.mark_assessments_stale(run_id, {paper_id})
        cached_path = state.assessment_for(run_id, paper_id, key)
        if cached_path and Path(cached_path).is_file():
            proposal: object = artifacts.read(Path(cached_path))
            assessment_path = cached_path
            if isinstance(proposal, dict):
                # Inputs returned to a known state (A -> B -> A): the cached decision is
                # current again, so the paper is no longer stale.
                state.set_paper_status(
                    run_id,
                    paper_id,
                    assessment=AssessmentOutcome(str(proposal.get("outcome", "pending"))),
                )
            reused += 1
        elif reviewed_file is not None:
            reviewed_payload = load_reviewed_assessment(
                reviewed_file,
                paper_id=paper_id,
                collection_dir=collection_dir or Path(),
                sources=registered,
                template_names=template_names,
            )
            reviewed_payload["batch"] = str(paper.get("batch", ""))
            reviewed_payload["cache_key"] = key
            if paper.get("role") == "development_contaminated":
                reviewed_payload["assumptions"].append(HOLDOUT_NOTE)
            assessment_record = artifacts.write("assessment", reviewed_payload)
            state.record_assessment(
                run_id,
                f"{paper_id}:{key[:16]}",
                paper_id,
                key,
                str(assessment_record.path),
                AssessmentOutcome(str(reviewed_payload["outcome"])),
            )
            proposal = reviewed_payload
            assessment_path = str(assessment_record.path)
            created += 1
        else:
            typed = replace(provider.assess(request), cache_key=key)
            assessment_record = artifacts.write("assessment", typed.as_dict())
            state.record_assessment(
                run_id,
                f"{paper_id}:{key[:16]}",
                paper_id,
                key,
                str(assessment_record.path),
                typed.outcome,
            )
            proposal = typed.as_dict()
            assessment_path = str(assessment_record.path)
            created += 1
        if not isinstance(proposal, dict):
            continue
        rows.append(
            {
                "paper_id": paper_id,
                "batch": paper.get("batch", ""),
                "assessment_path": assessment_path,
                "provider": proposal.get("provider", ""),
                "outcome": proposal.get("outcome", ""),
                "evidence_refs": len(proposal.get("evidence_refs", [])),
                "supported_needs": len(proposal.get("supported_needs", [])),
                "gaps": proposal.get("gaps", []),
                "missing_inputs": proposal.get("missing_inputs", []),
                "review_state": proposal.get("review_state", ""),
            }
        )
        outcome = str(proposal.get("outcome", AssessmentOutcome.PENDING))
        counts[outcome] = counts.get(outcome, 0) + 1
    result: dict[str, Any] = {
        "schema": ASSESSMENT_SCHEMA,
        "run_id": run_id,
        "provider": provider.provider_id,
        "prompt": provider.prompt_id,
        "inventory_signature": signature,
        "catalog_digest": catalog.get("digest", "unavailable"),
        "assessments": rows,
        "counts": counts,
        "reused": reused,
        "created": created,
    }
    summary_record = artifacts.write("assessment-summary", result)
    result["artifact_path"] = str(summary_record.path)
    result["artifact_sha256"] = summary_record.sha256
    return result
