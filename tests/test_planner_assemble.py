"""Assembly copies anchors from evidence, derives timing and keeps the revision verifiable."""

from typing import Any
from uuid import UUID

import pytest
from menumotion_api.planner.assemble import assemble_document, cited_subset, scoped_issues
from menumotion_api.planner.contracts import (
    Catalog,
    InstructionReport,
    PlanProposal,
    SimulationGate,
    TemplateInfo,
    ValidatedPlan,
)
from menumotion_api.revision_rules import checked_document, sealed_document

from menumotion_specs.canonical import seal
from menumotion_specs.models import (
    Author,
    ClaimEvidence,
    DatasetAnchor,
    DatasetEvidence,
    EvidencePack,
    Finding,
    Issue,
    PageAnchor,
    ResearchBrief,
)

PROJECT = UUID("00000000-0000-4000-8000-0000000000aa")
PDF = "sha256:" + "a" * 64
CSV = "sha256:" + "b" * 64
CLOSED: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}


def claim(identity: str, page: int) -> ClaimEvidence:
    text = f"Synthetic statement {identity} for assembly checks."
    return ClaimEvidence(
        id=identity,
        statement=text,
        evidence_label="model_output",
        source=PageAnchor(artifact_hash=PDF, page=page, quote=text),
        quote_verified=True,
    )


def pack() -> EvidencePack:
    dataset = DatasetEvidence(
        id="d1",
        description="Synthetic speed rows",
        evidence_label="model_output",
        source=DatasetAnchor(dataset_hash=CSV, columns=["fuel", "speed"]),
        units={"fuel": "wt%", "speed": "um/s"},
    )
    claims = [claim(f"c{index}", index) for index in range(1, 6)]
    return seal(EvidencePack(items=[*claims, dataset]))


def brief() -> ResearchBrief:
    return seal(
        ResearchBrief(
            problem="Synthetic problem.",
            method="Synthetic method.",
            findings=[Finding(text="Synthetic finding.", evidence_ids=["c1"])],
            limitations=["Synthetic limitation."],
        )
    )


def catalog() -> Catalog:
    def template(name: str, adapter: str, surface: str, **extra: Any) -> TemplateInfo:
        return TemplateInfo.model_validate(
            {
                "name": name,
                "adapter": adapter,
                "surface": surface,
                "description": "Test template.",
                "params_schema": CLOSED,
                "data": "none",
                "allowed_labels": ["illustration", "model_output"],
                "representative_frame": "Finished frame.",
                **extra,
            }
        )

    return Catalog(
        templates=(
            template("title_card@1", "manim", "video"),
            template("line_reveal@1", "matplotlib", "video", data="dataset", chart=True),
            template("csv_explorer@1", "threejs", "lab", lab_mode="data_explorer", chart=True),
        )
    )


def proposal() -> PlanProposal:
    return PlanProposal.model_validate(
        {
            "scenes": [
                {
                    "id": "s1",
                    "title": "Question",
                    "evidence_label": "illustration",
                    "narration": "A synthetic question.",
                    "duration_s": 30.5,
                    "evidence_ids": ["c2"],
                    "template": "title_card@1",
                },
                {
                    "id": "s2",
                    "title": "Speed",
                    "evidence_label": "model_output",
                    "narration": "Synthetic speeds rise with assigned fuel.",
                    "duration_s": 40.25,
                    "evidence_ids": ["c3", "d1", "c3"],
                    "template": "line_reveal@1",
                    "params": {"dataset_id": "d1", "x": "fuel", "y": "speed"},
                },
                {
                    "id": "s3",
                    "title": "Fluid flow",
                    "evidence_label": "illustration",
                    "narration": "No template can show the requested flow.",
                    "duration_s": 30,
                    "evidence_ids": ["c4"],
                    "template": None,
                    "unsupported_request": "Live 3D fluid simulation was requested.",
                    "nearest_alternative": "title_card@1",
                },
            ],
            "lab": {
                "mode": "data_explorer",
                "template": "csv_explorer@1",
                "evidence_label": "model_output",
                "params": [
                    {
                        "id": "fuel",
                        "label": "Fuel",
                        "unit": "wt%",
                        "min": 0,
                        "max": 10,
                        "default": 2,
                        "source": "c5",
                    }
                ],
                "charts": [
                    {
                        "id": "speed",
                        "title": "Speed",
                        "dataset_id": "d1",
                        "x": "fuel",
                        "y": ["speed"],
                    }
                ],
                "chapters": [
                    {
                        "id": "l1",
                        "title": "Compare fuel",
                        "viewer_goal": "Compare rows.",
                        "preset": {"fuel": 2},
                        "visible_controls": ["fuel"],
                        "chart": "speed",
                        "takeaway": "Rows are synthetic.",
                        "evidence_label": "model_output",
                        "evidence_ids": ["d1"],
                    }
                ],
                "assumptions": ["All rows are synthetic."],
            },
            "page": {
                "title": "Synthetic page",
                "sections": [{"kind": "abstract", "title": "Summary", "evidence_ids": ["c1"]}],
            },
        }
    )


def validated(issues: tuple[Issue, ...] = ()) -> ValidatedPlan:
    return ValidatedPlan(
        plan=proposal(),
        issues=issues,
        simulation=SimulationGate(supported=True),
        blocking=False,
    )


def test_assembled_document_is_a_verifiable_synthetic_revision() -> None:
    warning = Issue(code="label_corrected", severity="warning", message="x", field_path="scenes/1")
    document = assemble_document(
        validated((warning,)),
        project_id=PROJECT,
        brief=brief(),
        pack=pack(),
        catalog=catalog(),
        authors=[Author(name="Placeholder")],
    )
    project = checked_document(sealed_document(document, 1, None), synthetic=True)
    scenes = project.storyboard.scenes
    assert [(scene.narration.start, scene.narration.end) for scene in scenes] == [
        (0.0, 30.5),
        (30.5, 70.75),
        (70.75, 100.75),
    ]
    assert [source.evidence_id for source in scenes[1].sources] == ["c3", "d1"]
    assert scenes[1].unresolved == [warning]
    assert scenes[1].visual is not None and scenes[1].visual.adapter == "matplotlib"
    assert scenes[2].visual is None and scenes[2].unresolved[0].code == "unsupported_visual"
    assert "title_card@1" in scenes[2].unresolved[0].message
    assert project.lab is not None and project.lab.chapters[0].sources[0].evidence_id == "d1"
    assert project.page.status == "synthetic_fixture"


def test_revision_embeds_only_cited_claims_but_all_datasets() -> None:
    subset = cited_subset(pack(), brief(), validated())
    assert {item.id for item in subset.items} == {"c1", "c2", "c3", "c4", "c5", "d1"}
    sparse = validated().plan.model_copy(update={"lab": None})
    trimmed = ValidatedPlan(
        plan=sparse.model_copy(update={"scenes": sparse.scenes[:1], "page": sparse.page}),
        issues=(),
        simulation=SimulationGate(supported=True),
        blocking=False,
    )
    assert {item.id for item in cited_subset(pack(), brief(), trimmed).items} == {"c1", "c2", "d1"}


def test_scoped_issue_paths_route_to_items_and_project() -> None:
    issues = [
        Issue(code="a", severity="warning", message="m", field_path="scenes/0/template"),
        Issue(code="b", severity="warning", message="m", field_path="lab/chapters/1"),
        Issue(code="c", severity="warning", message="m", field_path="scenes"),
        Issue(code="d", severity="warning", message="m", field_path="instructions"),
    ]
    scoped, general = scoped_issues(issues)
    assert [issue.code for issue in scoped[("scenes", 0)]] == ["a"]
    assert [issue.code for issue in scoped[("lab/chapters", 1)]] == ["b"]
    assert [issue.code for issue in general] == ["c", "d"]


def test_simulations_cannot_be_assembled_without_reviewed_model() -> None:
    plan = proposal()
    assert plan.lab is not None
    lab = plan.lab.model_copy(update={"mode": "reviewed_simulation"})
    with pytest.raises(ValueError, match="reviewed model"):
        assemble_document(
            ValidatedPlan(
                plan=plan.model_copy(update={"lab": lab}),
                issues=(),
                simulation=SimulationGate(supported=True),
                blocking=False,
            ),
            project_id=PROJECT,
            brief=brief(),
            pack=pack(),
            catalog=catalog(),
            authors=[Author(name="Placeholder")],
        )


def test_instruction_report_respects_d7_bounds() -> None:
    with pytest.raises(ValueError):
        InstructionReport(target_seconds=30)
    assert InstructionReport(target_seconds=125).target_seconds == 125


def test_chartless_chapter_keeps_suggested_alternative_beside_other_findings() -> None:
    from menumotion_api.planner.assemble import _chapter
    from menumotion_api.planner.contracts import ProposedChapter

    from menumotion_specs.models import EvidencePack, Issue

    proposed = ProposedChapter(
        id="limits",
        title="What this lab does not show",
        viewer_goal="See the limits",
        chart=None,
        takeaway="Limits.",
        evidence_label="model_output",
        evidence_ids=[],
    )
    finding = Issue(
        code="unsupported_without_reason",
        severity="error",
        message="A chapter without a chart requires an explanation.",
    )
    chapter = _chapter(0, proposed, EvidencePack(items=[]), [finding])
    codes = [issue.code for issue in chapter.unresolved]
    assert codes == ["unsupported_without_reason", "unsupported_chapter"]
    assert "Nearest available alternative: a data explorer chart." in chapter.unresolved[1].message


def test_only_gated_implemented_feedback_model_can_be_assembled() -> None:
    from menumotion_api.planner.assemble import build_lab

    plan = proposal()
    assert plan.lab is not None
    lab = plan.lab.model_copy(
        update={"mode": "reviewed_simulation", "template": "feedback_delay_lab@1"}
    )
    accepted = validated().model_copy(update={"plan": plan.model_copy(update={"lab": lab})})
    result = build_lab(accepted, pack(), seed=42)
    assert result is not None
    assert result.model_version == "information-horizon-gaussian@1"
    assert result.evidence_label == "model_output"
    assert result.reference_cases[0].expected == 492.7
    assert all(c.evidence_label == "model_output" for c in result.chapters)
    for mode, template, supported in (
        ("reviewed_simulation", "feedback_delay_lab@1", False),
        ("reviewed_simulation", "missing@1", True),
        ("declarative_simulation", "feedback_delay_lab@1", True),
    ):
        invalid = accepted.model_copy(
            update={
                "plan": plan.model_copy(
                    update={"lab": lab.model_copy(update={"mode": mode, "template": template})}
                ),
                "simulation": SimulationGate(supported=supported),
            }
        )
        with pytest.raises(ValueError, match="reviewed model"):
            build_lab(invalid, pack(), seed=42)
