"""Task 3.3.6: deterministic assembly of shared Scene/Lab/Page specs from a validated plan.

The model never writes quotes, anchors or hashes. Sources are copied from the
immutable evidence pack by ID, narration times are derived from durations, and
plan issues scoped to a scene or chapter become that item's ``unresolved`` list.
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal
from uuid import UUID

from menumotion_api.planner.contracts import Catalog, ProposedChapter, ValidatedPlan
from menumotion_api.planner.feedback_lab import (
    MODEL_VERSION,
    bind_model,
    reference_cases,
)
from menumotion_api.planner.feedback_lab import (
    TEMPLATE as FEEDBACK_TEMPLATE,
)
from menumotion_api.planner.renderers import generation_for
from menumotion_specs.canonical import seal
from menumotion_specs.models import (
    Author,
    ChartSpec,
    DatasetEvidence,
    EvidencePack,
    FigureEvidence,
    Issue,
    LabChapterSpec,
    LabSpec,
    Narration,
    PageSection,
    PageSpec,
    Parameter,
    ResearchBrief,
    SceneSpec,
    SourceRef,
    StoryboardSpec,
    Visual,
)

DEFAULT_SEED = 42
NarrationSource = Literal["voiceover", "script", "silent"]
PageStatus = Literal["synthetic_fixture", "preprint", "peer_reviewed", "unreviewed"]
_SCOPED = re.compile(r"^(scenes|lab/chapters)/(\d+)(?:/|$)")
type Scoped = dict[tuple[str, int], list[Issue]]


def scoped_issues(issues: Sequence[Issue]) -> tuple[Scoped, list[Issue]]:
    """Split issues into per-item (scene/chapter index) and project-level lists."""
    scoped: Scoped = {}
    general: list[Issue] = []
    for issue in issues:
        match = _SCOPED.match(issue.field_path)
        if match:
            scoped.setdefault((match[1], int(match[2])), []).append(issue)
        else:
            general.append(issue)
    return scoped, general


def sources_for(pack: EvidencePack, evidence_ids: Sequence[str]) -> list[SourceRef]:
    items = {item.id: item for item in pack.items}
    return [
        SourceRef(evidence_id=identity, anchor=items[identity].source)
        for identity in dict.fromkeys(evidence_ids)
        if identity in items
    ]


def cited_subset(
    pack: EvidencePack, brief: ResearchBrief, validated: ValidatedPlan
) -> EvidencePack:
    """Evidence embedded in the revision: everything the plan or brief cites, plus all
    datasets and figures. The complete pack stays immutable in its bundle record;
    embedding all ~400 claims would exceed the 256 KiB revision bound."""
    plan = validated.plan
    cited: set[str] = {identity for finding in brief.findings for identity in finding.evidence_ids}
    for scene in plan.scenes:
        cited.update(scene.evidence_ids)
    if plan.lab is not None:
        cited.update(param.source for param in plan.lab.params if param.source)
        cited.update(chart.dataset_id for chart in plan.lab.charts)
        for chapter in plan.lab.chapters:
            cited.update(chapter.evidence_ids)
    for section in plan.page.sections:
        cited.update(section.evidence_ids)
    items = [
        item
        for item in pack.items
        if item.id in cited or isinstance(item, DatasetEvidence | FigureEvidence)
    ]
    return EvidencePack(items=items, unresolved=list(pack.unresolved))


def _unsupported(code: str, message: str, path: str) -> Issue:
    return Issue(code=code, severity="warning", message=message, field_path=path)


def build_storyboard(
    validated: ValidatedPlan,
    pack: EvidencePack,
    catalog: Catalog,
    *,
    narration_source: NarrationSource,
    figure_treatments: Mapping[str, str] | None = None,
    production_style: Literal["basic", "detailed"] | None = None,
) -> StoryboardSpec:
    scoped, _ = scoped_issues(validated.issues)
    scenes: list[SceneSpec] = []
    start = 0.0
    for index, proposed in enumerate(validated.plan.scenes):
        end = round(start + proposed.duration_s, 2)
        unresolved = list(scoped.get(("scenes", index), []))
        evidence_label = proposed.evidence_label
        template = catalog.get(proposed.template) if proposed.template else None
        visual = (
            Visual(adapter=template.adapter, template=template.name, params=dict(proposed.params))
            if template is not None
            else None
        )
        if proposed.direction is not None and visual is None:
            figures = [
                item
                for item in pack.items
                if isinstance(item, FigureEvidence) and item.id in proposed.evidence_ids
            ]
            originals = [
                item
                for item in figures
                if (figure_treatments or {}).get(item.id, "original")
                in {"original", "enhance", "animate_original"}
            ]
            if originals:
                from menumotion_api.planner.generated_video import source_image_fallback

                visual = Visual.model_validate(
                    source_image_fallback(originals, proposed.narration).model_dump()
                )
                evidence_label = originals[0].evidence_label
                if all(
                    (figure_treatments or {}).get(f.id, "original") in {"original", "enhance"}
                    for f in originals
                ):
                    visual = visual.model_copy(
                        update={
                            "params": {
                                **visual.params,
                                **({"focus": None} if len(originals) == 2 else {"motion": "none"}),
                            }
                        }
                    )
            else:
                unresolved.append(
                    Issue(
                        code="scene_not_generated",
                        severity="error",
                        message="Custom animation is not generated yet.",
                        field_path="visual",
                    )
                )
        if (
            visual is None
            and proposed.direction is None
            and not any(item.code == "unsupported_visual" for item in unresolved)
        ):
            hint = proposed.nearest_alternative or "a labelled placeholder"
            reason = proposed.unsupported_request or "No catalog template can build this visual."
            unresolved.append(
                _unsupported(
                    "unsupported_visual",
                    f"{reason} Nearest available alternative: {hint}.",
                    f"scenes/{index}/template",
                )
            )
        scenes.append(
            SceneSpec(
                id=proposed.id,
                title=proposed.title,
                evidence_label=evidence_label,
                narration=Narration(
                    source=narration_source,
                    start=round(start, 2),
                    end=end,
                    text=proposed.narration,
                ),
                sources=sources_for(pack, proposed.evidence_ids),
                visual=visual,
                unresolved=unresolved,
                generation=generation_for(proposed),
                direction=proposed.direction,
            )
        )
        start = end
    return StoryboardSpec(
        scenes=scenes,
        production_style=production_style
        or ("detailed" if any(s.direction for s in scenes) else None),
    )


def _chapter(
    index: int, proposed: ProposedChapter, pack: EvidencePack, issues: list[Issue]
) -> LabChapterSpec:
    unresolved = list(issues)
    # Other findings (such as a missing reason) must not hide the suggested alternative.
    if proposed.chart is None and not any(i.code == "unsupported_chapter" for i in unresolved):
        unresolved.append(
            _unsupported(
                "unsupported_chapter",
                (proposed.unsupported_request or "No lab chart can build this chapter.")
                + " Nearest available alternative: a data explorer chart.",
                f"lab/chapters/{index}/chart",
            )
        )
    return LabChapterSpec(
        id=proposed.id,
        title=proposed.title,
        viewer_goal=proposed.viewer_goal,
        preset=dict(proposed.preset),
        visible_controls=list(proposed.visible_controls),
        chart=proposed.chart,
        takeaway=proposed.takeaway,
        evidence_label=proposed.evidence_label,
        sources=sources_for(pack, proposed.evidence_ids),
        unresolved=unresolved,
    )


def build_lab(validated: ValidatedPlan, pack: EvidencePack, *, seed: int) -> LabSpec | None:
    lab = validated.plan.lab
    if lab is None:
        return None
    reviewed = lab.mode == "reviewed_simulation" and lab.template == FEEDBACK_TEMPLATE
    if lab.mode in {"reviewed_simulation", "declarative_simulation"} and not (
        reviewed and validated.simulation.supported
    ):
        raise ValueError("Simulations require a reviewed model version and reference cases")
    scoped, _ = scoped_issues(validated.issues)
    result = LabSpec(
        mode=lab.mode,
        template=lab.template,
        model_version=MODEL_VERSION if reviewed else None,
        evidence_label=lab.evidence_label,
        params=[Parameter.model_validate(param.model_dump()) for param in lab.params],
        seed=seed,
        chapters=[
            _chapter(index, chapter, pack, scoped.get(("lab/chapters", index), []))
            for index, chapter in enumerate(lab.chapters)
        ],
        charts=[ChartSpec.model_validate(chart.model_dump()) for chart in lab.charts],
        assumptions=list(lab.assumptions),
        reference_cases=reference_cases() if reviewed else [],
    )
    return bind_model(result) if reviewed else result


def build_page(
    validated: ValidatedPlan, *, authors: Sequence[Author], status: PageStatus
) -> PageSpec:
    return PageSpec(
        title=validated.plan.page.title,
        authors=list(authors),
        status=status,
        sections=[
            PageSection(
                kind=section.kind,
                title=section.title,
                text=section.text,
                evidence_ids=list(dict.fromkeys(section.evidence_ids)),
            )
            for section in validated.plan.page.sections
        ],
        citations=[],
        licenses=[],
        public_files=[],
    )


def assemble_document(
    validated: ValidatedPlan,
    *,
    project_id: UUID,
    brief: ResearchBrief,
    pack: EvidencePack,
    catalog: Catalog,
    authors: Sequence[Author],
    page_status: PageStatus = "synthetic_fixture",
    narration_source: NarrationSource = "script",
    seed: int = DEFAULT_SEED,
    figure_treatments: Mapping[str, str] | None = None,
    production_style: Literal["basic", "detailed"] | None = None,
) -> dict[str, Any]:
    """Unsealed ``ProjectSpec`` content for ``revisions.append_revision`` (which seals it)."""
    subset = cited_subset(pack, brief, validated)
    return {
        "schema_version": "1.0.0",
        "project_id": str(project_id),
        "revision": 1,
        "parent_hash": None,
        "content_hash": None,
        "brief": brief.model_dump(mode="json"),
        "evidence": seal(subset).model_dump(mode="json"),
        "storyboard": build_storyboard(
            validated,
            subset,
            catalog,
            narration_source=narration_source,
            figure_treatments=figure_treatments,
            production_style=production_style,
        ).model_dump(mode="json"),
        "lab": None
        if (lab := build_lab(validated, subset, seed=seed)) is None
        else lab.model_dump(mode="json"),
        "page": build_page(validated, authors=authors, status=page_status).model_dump(mode="json"),
    }
