"""Deterministic validation of a planner's research-coverage report."""

from collections.abc import Mapping, Sequence, Set
from typing import Annotated, Literal

from pydantic import Field

from menumotion_api.llm.types import ClosedModel
from menumotion_specs.models import Issue

Ident = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]

CoverageElement = Literal[
    "context",
    "problem",
    "objective",
    "novelty",
    "methodology",
    "evaluation",
    "results",
    "validation",
    "limitations",
    "impact",
]
CoverageStatus = Literal["covered", "missing_in_source", "not_applicable", "omitted"]

ELEMENTS: tuple[CoverageElement, ...] = (
    "context",
    "problem",
    "objective",
    "novelty",
    "methodology",
    "evaluation",
    "results",
    "validation",
    "limitations",
    "impact",
)
ELEMENT_LABELS: dict[CoverageElement, str] = {
    "context": "Research context",
    "problem": "Problem or gap",
    "objective": "Research question or objective",
    "novelty": "Novelty",
    "methodology": "Methodology",
    "evaluation": "Experiments or evaluation",
    "results": "Results and findings",
    "validation": "Validation, uncertainty and reliability",
    "limitations": "Limitations and failure cases",
    "impact": "Impact and implications",
}


class CoverageClaim(ClosedModel):
    element: CoverageElement
    status: CoverageStatus
    evidence_ids: list[Ident] = Field(default_factory=list, max_length=12)
    scene_ids: list[Ident] = Field(default_factory=list, max_length=12)
    reason: str = Field(default="", max_length=400)


class CoverageEntry(ClosedModel):
    element: CoverageElement
    label: str
    status: CoverageStatus
    evidence_ids: list[str]
    scene_ids: list[str]
    reason: str
    assessed: bool


class CoverageReport(ClosedModel):
    version: Literal["coverage-v1"] = "coverage-v1"
    entries: list[CoverageEntry]


def _unique_known(ids: Sequence[str], known: Set[str]) -> tuple[list[str], list[str]]:
    kept: list[str] = []
    unknown: list[str] = []
    for item in ids:
        if item not in known:
            if item not in unknown:
                unknown.append(item)
        elif item not in kept:
            kept.append(item)
    return kept, unknown


def coverage_report(
    proposed: Sequence[CoverageClaim],
    *,
    evidence_ids: Set[str],
    scene_evidence: Mapping[str, Set[str]],
    author_omitted: Set[str] = frozenset(),
) -> tuple[CoverageReport, list[Issue]]:
    issues: list[Issue] = []
    claims: dict[CoverageElement, CoverageClaim] = {}
    for item in proposed:
        element = item.element
        label = ELEMENT_LABELS[element]
        if element in claims:
            issues.append(
                Issue(
                    code="coverage_duplicate_element",
                    severity="warning",
                    message=f"Duplicate report for {label}; keeping the first claim.",
                    field_path=f"coverage/{element}",
                )
            )
            continue
        claims[element] = item

    entries: list[CoverageEntry] = []
    for element in ELEMENTS:
        label = ELEMENT_LABELS[element]
        path = f"coverage/{element}"
        claim: CoverageClaim | None = claims.get(element)
        if claim is None:
            status: CoverageStatus = "missing_in_source"
            reason = "Not assessed by the planner."
            if element in author_omitted:
                status = "omitted"
                reason = "Left out at the author's request."
            entries.append(
                CoverageEntry(
                    element=element,
                    label=label,
                    status=status,
                    evidence_ids=[],
                    scene_ids=[],
                    reason=reason,
                    assessed=False,
                )
            )
            issues.append(
                Issue(
                    code="coverage_not_assessed",
                    severity="info",
                    message=f"The planner did not assess {label}.",
                    field_path=path,
                )
            )
        else:
            kept_evidence, unknown_evidence = _unique_known(claim.evidence_ids, evidence_ids)
            kept_scenes, unknown_scenes = _unique_known(claim.scene_ids, scene_evidence.keys())
            unknown = unknown_evidence + unknown_scenes
            if unknown:
                issues.append(
                    Issue(
                        code="coverage_unknown_reference",
                        severity="warning",
                        message=(
                            f"Unknown references were dropped for {label}: {', '.join(unknown)}."
                        ),
                        field_path=path,
                        evidence_ids=kept_evidence,
                    )
                )

            status = claim.status
            entry_evidence = list(kept_evidence)
            entry_scenes = list(kept_scenes)
            reason = claim.reason

            if status == "covered":
                if not entry_evidence:
                    status = "missing_in_source"
                    entry_evidence = []
                    entry_scenes = []
                    reason = "Claimed in the plan but not supported by the source."
                    issues.append(
                        Issue(
                            code="coverage_unsupported",
                            severity="warning",
                            message=(
                                f"{label} was claimed but no source evidence supports it; "
                                "it must not be presented as a finding"
                            ),
                            field_path=path,
                        )
                    )
                elif not entry_scenes:
                    status = "omitted"
                    reason = "Supported by the source but not shown in the video."
                    issues.append(
                        Issue(
                            code="coverage_not_in_video",
                            severity="info",
                            message=(
                                f"{label} is supported by the source but is not shown in the video."
                            ),
                            field_path=path,
                            evidence_ids=entry_evidence,
                        )
                    )
                else:
                    for scene_id in entry_scenes:
                        if scene_evidence[scene_id].isdisjoint(entry_evidence):
                            issues.append(
                                Issue(
                                    code="coverage_scene_unsupported",
                                    severity="warning",
                                    message=(
                                        f"Scene {scene_id} does not cite source evidence "
                                        f"for {label}."
                                    ),
                                    field_path=path,
                                    evidence_ids=entry_evidence,
                                )
                            )
            elif status == "missing_in_source":
                if entry_evidence or entry_scenes:
                    issues.append(
                        Issue(
                            code="coverage_contradictory",
                            severity="warning",
                            message=(
                                f"{label} was reported as missing in the source but references "
                                "evidence or scenes."
                            ),
                            field_path=path,
                            evidence_ids=entry_evidence,
                        )
                    )
                entry_evidence = []
                entry_scenes = []
                issues.append(
                    Issue(
                        code="coverage_missing",
                        severity="info",
                        message=(
                            f"The source does not report {label}; the video does not invent it."
                        ),
                        field_path=path,
                    )
                )
                if not reason:
                    reason = "Not reported in the source."
            elif status in ("not_applicable", "omitted") and not reason:
                issues.append(
                    Issue(
                        code="coverage_reason_missing",
                        severity="warning",
                        message=f"No reason was given for the status of {label}.",
                        field_path=path,
                    )
                )
                reason = "No reason given."

            if element in author_omitted:
                if status == "covered":
                    issues.append(
                        Issue(
                            code="coverage_author_omission_violated",
                            severity="error",
                            message=(
                                f"{label} is covered in the video even though the author asked "
                                "to leave it out."
                            ),
                            field_path=path,
                            evidence_ids=entry_evidence,
                        )
                    )
                else:
                    status = "omitted"
                    reason = "Left out at the author's request."
                    entry_scenes = []

            entries.append(
                CoverageEntry(
                    element=element,
                    label=label,
                    status=status,
                    evidence_ids=entry_evidence,
                    scene_ids=entry_scenes,
                    reason=reason,
                    assessed=True,
                )
            )

    return CoverageReport(entries=entries), issues
