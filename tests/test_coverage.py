import pytest
from menumotion_api.planner.coverage import (
    ELEMENTS,
    CoverageClaim,
    CoverageElement,
    CoverageStatus,
    coverage_report,
)

from menumotion_specs.models import Issue

ALL_EVIDENCE = frozenset(f"e{i}" for i in range(len(ELEMENTS)))
ALL_SCENES = {f"s{i}": frozenset({f"e{i}"}) for i in range(len(ELEMENTS))}


def claim(
    element: CoverageElement,
    status: CoverageStatus = "covered",
    evidence_ids: list[str] | None = None,
    scene_ids: list[str] | None = None,
    reason: str = "Supported by the paper.",
) -> CoverageClaim:
    return CoverageClaim(
        element=element,
        status=status,
        evidence_ids=[] if evidence_ids is None else evidence_ids,
        scene_ids=[] if scene_ids is None else scene_ids,
        reason=reason,
    )


def all_claims() -> list[CoverageClaim]:
    return [
        claim(element, evidence_ids=[f"e{i}"], scene_ids=[f"s{i}"])
        for i, element in enumerate(ELEMENTS)
    ]


def codes(issues: list[Issue]) -> set[str]:
    return {issue.code for issue in issues}


def one(issues: list[Issue], code: str) -> Issue:
    return next(issue for issue in issues if issue.code == code)


def test_full_happy_path() -> None:
    report, issues = coverage_report(
        all_claims(), evidence_ids=ALL_EVIDENCE, scene_evidence=ALL_SCENES
    )
    assert report.version == "coverage-v1"
    assert len(report.entries) == 10
    assert all(entry.status == "covered" and entry.assessed for entry in report.entries)
    assert all(issue.severity != "warning" for issue in issues)
    assert issues == []


def test_missing_element_is_not_assessed() -> None:
    report, issues = coverage_report(
        [claim("context", evidence_ids=["e0"], scene_ids=["s0"])],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    validation = report.entries[ELEMENTS.index("validation")]
    assert validation.status == "missing_in_source"
    assert validation.assessed is False
    assert validation.reason == "Not assessed by the planner."
    assert "coverage_not_assessed" in codes(issues)
    issue = next(i for i in issues if i.field_path == "coverage/validation")
    assert issue.code == "coverage_not_assessed"


def test_covered_without_evidence_becomes_missing_in_source() -> None:
    report, issues = coverage_report(
        [claim("context", evidence_ids=[], scene_ids=["s0"])],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    entry = report.entries[0]
    assert entry.status == "missing_in_source"
    assert entry.evidence_ids == []
    assert entry.scene_ids == []
    assert "coverage_unsupported" in codes(issues)
    message = one(issues, "coverage_unsupported").message
    assert "Research context" in message
    assert "must not be presented as a finding" in message


def test_covered_with_evidence_but_no_scene_becomes_omitted() -> None:
    report, issues = coverage_report(
        [claim("results", evidence_ids=["e6"])],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    entry = report.entries[ELEMENTS.index("results")]
    assert entry.status == "omitted"
    assert entry.evidence_ids == ["e6"]
    assert entry.reason == "Supported by the source but not shown in the video."
    assert "coverage_not_in_video" in codes(issues)


def test_unknown_ids_are_dropped_and_duplicates_removed() -> None:
    report, issues = coverage_report(
        [
            claim(
                "context",
                evidence_ids=["e0", "e0", "ghost-evidence"],
                scene_ids=["s0", "s0", "ghost-scene"],
            )
        ],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    entry = report.entries[0]
    assert entry.evidence_ids == ["e0"]
    assert entry.scene_ids == ["s0"]
    issue = one(issues, "coverage_unknown_reference")
    assert "ghost-evidence" in issue.message
    assert "ghost-scene" in issue.message
    assert issue.evidence_ids == ["e0"]
    assert "ghost-evidence" not in issue.evidence_ids


def test_scene_citing_other_evidence_is_warned_but_kept() -> None:
    report, issues = coverage_report(
        [claim("context", evidence_ids=["e0"], scene_ids=["s1"])],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    assert report.entries[0].scene_ids == ["s1"]
    issue = one(issues, "coverage_scene_unsupported")
    assert "s1" in issue.message
    assert "Research context" in issue.message


def test_duplicate_element_keeps_first_claim() -> None:
    report, issues = coverage_report(
        [
            claim("context", evidence_ids=["e0"], scene_ids=["s0"], reason="First."),
            claim("context", evidence_ids=["e1"], scene_ids=["s1"], reason="Second."),
        ],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    entry = report.entries[0]
    assert entry.evidence_ids == ["e0"]
    assert entry.reason == "First."
    assert "coverage_duplicate_element" in codes(issues)
    assert len(report.entries) == 10


def test_missing_in_source_with_ids_is_contradictory() -> None:
    report, issues = coverage_report(
        [
            claim(
                "novelty",
                status="missing_in_source",
                evidence_ids=["e3"],
                scene_ids=["s3"],
                reason="",
            )
        ],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    entry = report.entries[ELEMENTS.index("novelty")]
    assert entry.evidence_ids == []
    assert entry.scene_ids == []
    assert entry.reason == "Not reported in the source."
    assert "coverage_contradictory" in codes(issues)
    assert "coverage_missing" in codes(issues)


@pytest.mark.parametrize("status", ["not_applicable", "omitted"])
def test_empty_reason_is_warned_and_filled(status: CoverageStatus) -> None:
    report, issues = coverage_report(
        [claim("limitations", status=status, reason="")],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
    )
    entry = report.entries[ELEMENTS.index("limitations")]
    assert entry.status == status
    assert entry.reason == "No reason given."
    assert "coverage_reason_missing" in codes(issues)


def test_author_omission_violated_is_error() -> None:
    report, issues = coverage_report(
        [claim("context", evidence_ids=["e0"], scene_ids=["s0"])],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
        author_omitted=frozenset({"context"}),
    )
    entry = report.entries[0]
    assert entry.status == "covered"
    assert entry.scene_ids == ["s0"]
    issue = one(issues, "coverage_author_omission_violated")
    assert issue.severity == "error"
    assert "Research context" in issue.message
    assert issue.field_path == "coverage/context"


def test_author_omission_honoured() -> None:
    report, issues = coverage_report(
        [claim("context", status="not_applicable", evidence_ids=["e0"], scene_ids=["s0"])],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
        author_omitted=frozenset({"context"}),
    )
    entry = report.entries[0]
    assert entry.status == "omitted"
    assert entry.evidence_ids == ["e0"]
    assert entry.scene_ids == []
    assert entry.reason == "Left out at the author's request."
    assert all(issue.field_path != "coverage/context" for issue in issues)


def test_author_omission_of_unreported_element() -> None:
    report, issues = coverage_report(
        [],
        evidence_ids=ALL_EVIDENCE,
        scene_evidence=ALL_SCENES,
        author_omitted=frozenset({"context"}),
    )
    entry = report.entries[0]
    assert entry.status == "omitted"
    assert entry.assessed is False
    assert entry.reason == "Left out at the author's request."
    assert "coverage_not_assessed" in codes(issues)
    assert all(issue.severity != "error" for issue in issues)


def test_output_order_always_matches_elements() -> None:
    for proposed in ([], all_claims(), [claim("impact"), claim("context"), claim("context")]):
        report, _ = coverage_report(proposed, evidence_ids=ALL_EVIDENCE, scene_evidence=ALL_SCENES)
        assert [entry.element for entry in report.entries] == list(ELEMENTS)
        assert [entry.label for entry in report.entries] == [
            report.entries[i].label for i in range(len(ELEMENTS))
        ]


def test_absent_validation_and_novelty_are_never_covered() -> None:
    present = [c for c in all_claims() if c.element not in ("novelty", "validation")]
    report, issues = coverage_report(present, evidence_ids=ALL_EVIDENCE, scene_evidence=ALL_SCENES)
    for element in ("novelty", "validation"):
        entry = report.entries[ELEMENTS.index(element)]
        assert entry.status == "missing_in_source"
        assert entry.assessed is False
        assert entry.evidence_ids == []
        assert entry.scene_ids == []
    assert {"coverage_not_assessed"}.issubset(codes(issues))

    reported_missing = present + [
        claim("novelty", status="missing_in_source", reason=""),
        claim("validation", status="missing_in_source", reason=""),
    ]
    report, issues = coverage_report(
        reported_missing, evidence_ids=ALL_EVIDENCE, scene_evidence=ALL_SCENES
    )
    for element in ("novelty", "validation"):
        entry = report.entries[ELEMENTS.index(element)]
        assert entry.status == "missing_in_source"
        assert entry.assessed is True
    assert {"coverage_missing"}.issubset(codes(issues))
