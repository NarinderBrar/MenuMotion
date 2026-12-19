"""Source-bound proposals derived from the actual revision, never model-owned readiness."""

from typing import Any

from menumotion_agent.adapters.image_compare import image_mode
from menumotion_agent.adapters.native_microscopy import TEMPLATE as NATIVE_TEMPLATE
from menumotion_agent.adapters.native_microscopy import image_mode as microscopy_image_mode
from menumotion_agent.adapters.priority_charts import TEMPLATES as CHART_TEMPLATES
from menumotion_agent.adapters.priority_charts import column_roles
from menumotion_agent.adapters.sandbox import get_adapter

from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import Catalog
from menumotion_specs.canonical import seal
from menumotion_specs.models import (
    DatasetEvidence,
    EvidencePack,
    FigureAssessment,
    FigureEvidence,
    FigureFidelity,
    FigureProductionBinding,
    FigureProposal,
    FigureReadiness,
    FigureTreatment,
    FigureWorkflow,
    SceneSpec,
    SourceRef,
)

NUMERIC = {"quantitative_plot", "heatmap", "signal", "table", "spatial_field"}
OBSERVATIONS = {"observation", "microscopy", "scientific_imaging", "image_comparison"}
# These categories need specialist templates/assets absent from this release's catalog.
SPECIALIST_RECONSTRUCTIONS = {"spatial_field", "geographic", "structure_3d"}
FIGURE_CHOICE_ISSUES = {
    "figure_excluded",
    "figure_source_required",
    "figure_recreation_required",
    "original_figure_modified",
    "selected_figure_missing",
    "figure_image_motion_required",
}
ACTION_DESCRIPTIONS = {
    "line_reveal@1": "Reveal curves from the bound source data.",
    "bar_compare@1": "Reveal source values on a zero baseline, then emphasize selected categories.",
    "benchmark_compare@1": "Compare supplied benchmark conditions on a shared scale.",
    "heatmap_reveal@1": "Reveal source cells on a fixed colour scale; mark missing pairs.",
    "histogram_reveal@1": "Count every source observation in stated bins; reveal bins in order.",
    "distribution_compare@1": "Show every observation per group with its box or violin summary.",
    "scatter_fit@1": "Reveal source observations and the selected fit.",
    "flow_chain@1": "Reveal the source-supported process in order.",
    "stage_sequence@1": "Reveal the recorded stages in order.",
    "cargo_transport@1": "Attach the cargo, transport it with the carrier, then release it.",
    "mechanism_sequence@1": "Animate the supported mechanism sequence.",
    "network_graph@1": "Follow the recorded nodes and directed connections.",
    "equation_build@1": "Reveal the cited equation term by term.",
    "equation_explain@1": "Reveal the cited equation, then highlight terms as they are narrated.",
    "linear_model_explain@1": "Rearrange the cited affine model, then reveal its computed curve.",
    "pipeline_trace@1": "Reveal the cited stages, then trace and highlight narrated steps.",
    "scalar_field_map@1": "Sweep-reveal source grid values on a fixed scale; mark regions.",
    "masked_field_compare@1": "Reveal two source fields on one scale; emphasize the mask.",
    "mesh_field@1": "Reveal source mesh values and vectors; emphasize regions.",
    "trajectory_playback@1": "Play source tracks forward in their declared frame and sampling.",
    "structure_trace@1": "Trace the deposited backbone while rotating; mark declared residues.",
    "ode_trace@1": "Reveal curves computed from the cited equations, labelled model output.",
    "volcano_plot@1": "Reveal source fold changes and adjusted p; mark cited thresholds.",
    "hero_object_closeup@1": "Show the selected illustrative object, camera view and action.",
    "title_card@1": "Present the scene title.",
}


def normalize_treatment(value: FigureTreatment) -> FigureTreatment:
    # Legacy enhance was retired in favour of original before this workflow.
    return "original" if value == "enhance" else value


def initial_workflow(
    document: dict[str, Any], choices: dict[str, FigureTreatment], analyses: list[dict[str, Any]]
) -> dict[str, Any]:
    figures = [i for i in document["evidence"]["items"] if i["kind"] == "figure"]
    known = {f["id"] for f in figures}
    workflow = FigureWorkflow(
        choices={f["id"]: normalize_treatment(choices.get(f["id"], "original")) for f in figures},
        assessments=[
            FigureAssessment.model_validate(a) for a in analyses if a["figure_id"] in known
        ],
    )
    result = {
        **document,
        "storyboard": {
            **document["storyboard"],
            "figure_workflow": workflow.model_dump(mode="json"),
        },
    }
    return refresh_workflow(result)


def binding_params(visual: Any) -> dict[str, Any]:
    """Binding parameters without a second copy of generated code: the scene holds it,
    and the binding's scene hash already pins that exact version (2026-11-20)."""
    params = dict(visual.params)
    if visual.adapter in {"manim_code", "blender_code"}:
        return {k: params[k] for k in ("code_hash", "render_style") if k in params}
    return params


def refresh_workflow(document: dict[str, Any]) -> dict[str, Any]:
    value = document["storyboard"].get("figure_workflow")
    if value is None:
        return document
    workflow = FigureWorkflow.model_validate(value)
    pack = EvidencePack.model_validate(document["evidence"])
    figures = {i.id: i for i in pack.items if isinstance(i, FigureEvidence)}
    if set(workflow.choices) != set(figures):
        raise ValueError("Figure choices must cover the accepted source figures")
    assessments = {a.figure_id: a for a in workflow.assessments}
    scenes = [seal(SceneSpec.model_validate(s)) for s in document["storyboard"]["scenes"]]
    catalog = stub_catalog()
    proposals = []
    for identity, figure in figures.items():
        treatment = normalize_treatment(workflow.choices[identity])
        proposals.append(
            proposal_for(
                figure,
                treatment,
                assessments.get(identity),
                scenes,
                pack,
                catalog,
                detailed=document["storyboard"].get("production_style") == "detailed",
            )
        )
    updated = workflow.model_copy(
        update={
            "choices": {k: normalize_treatment(v) for k, v in workflow.choices.items()},
            "proposals": proposals,
        }
    )
    return {
        **document,
        "storyboard": {
            **document["storyboard"],
            "figure_workflow": updated.model_dump(mode="json"),
        },
    }


def proposal_for(
    figure: FigureEvidence,
    treatment: FigureTreatment,
    assessment: FigureAssessment | None,
    scenes: list[SceneSpec],
    pack: EvidencePack,
    catalog: Catalog,
    *,
    detailed: bool = False,
) -> FigureProposal:
    evidence = {item.id: item for item in pack.items}
    related = [
        s
        for s in scenes
        if figure.id in {r.evidence_id for r in s.sources}
        or (
            s.visual
            and (
                s.visual.params.get("figure_id") == figure.id
                or (
                    s.visual.template == "image_compare@1"
                    and s.visual.params.get("comparison_id") == figure.id
                )
            )
        )
    ]
    sources = {figure.id: SourceRef(evidence_id=figure.id, anchor=figure.source)}
    text_only = bool(related) and all(scene.presentation == "text" for scene in related)
    missing: list[str] = []
    assumptions: list[str] = []
    requested_treatment = treatment
    from menumotion_api.scene_outcome import scene_outcome

    def chosen(scene: SceneSpec) -> bool:
        return bool(
            scene_outcome(scene.model_dump(mode="json"), detailed=detailed)["alternative_selected"]
        )

    if (
        treatment == "animate"
        and related
        and all(
            chosen(s)
            and s.visual
            and image_mode(s.visual.template, dict(s.visual.params), figure.id)
            in {"none", "guided"}
            for s in related
        )
    ):
        treatment = (
            "animate_original"
            if all(
                s.visual
                and image_mode(s.visual.template, dict(s.visual.params), figure.id) == "guided"
                for s in related
            )
            else "original"
        )
        assumptions.append(
            "The author selected a source-preserving alternative; "
            "the requested recreation remains in the generation history."
        )
    if (
        treatment == "animate"
        and related
        and all(
            (chosen(s) or (not detailed and s.direction is None))
            and s.generation
            and s.generation.route in {"fallback", "template"}
            and s.visual
            and image_mode(s.visual.template, dict(s.visual.params), figure.id) == "guided"
            for s in related
        )
    ):
        treatment = "animate_original"
        assumptions.append(
            "Recreation fell back to guided motion of the original figure; "
            "see scene generation notes."
        )
    bindings: list[FigureProductionBinding] = []
    readiness: FigureReadiness = "ready_for_review"
    fidelity: FigureFidelity = "source_preserving" if treatment != "animate" else "illustrative"
    category = assessment.kind if assessment else "unclassified"
    if treatment == "exclude":
        readiness = "treatment_mismatch" if related else "excluded"
        if related:
            missing.append(
                "Remove this figure's appearances and citations from video scenes; "
                "lab and page sources can remain."
            )
    elif not related:
        readiness = "missing_input"
        missing.append("Add a video scene citing this figure with the chosen treatment.")
    datasets = []
    for scene in related:
        scene_treatment = treatment
        if (
            requested_treatment == "animate"
            and (chosen(scene) or (not detailed and scene.direction is None))
            and scene.generation
            and scene.generation.route in {"fallback", "template"}
            and scene.visual
            and image_mode(scene.visual.template, dict(scene.visual.params), figure.id) == "guided"
        ):
            scene_treatment = "animate_original"
            assumptions.append(
                f"{scene.title}: recreation uses guided motion of the original figure."
            )
        for source in scene.sources:
            sources[source.evidence_id] = source
        visual = scene.visual
        template = catalog.get(visual.template) if visual else None
        if visual and visual.adapter in {"manim_code", "blender_code"}:
            from menumotion_agent.adapters.blender_code import BlenderCodeAdapter
            from menumotion_agent.adapters.manim_code import ManimCodeAdapter
            from menumotion_agent.adapters.sdk import catalog_entries

            from menumotion_api.planner.contracts import TemplateInfo

            code_adapter = (
                BlenderCodeAdapter() if visual.adapter == "blender_code" else ManimCodeAdapter()
            )
            template = TemplateInfo.model_validate(catalog_entries([code_adapter])[0])
        if (
            visual is None
            or template is None
            or template.status != "implemented"
            or template.adapter != visual.adapter
        ):
            readiness = "unavailable_capability"
            missing.append(f"{scene.title}: select an implemented production template.")
            continue
        try:
            adapter = get_adapter(visual.adapter)
        except ValueError:
            readiness = "unavailable_capability"
            missing.append(f"{scene.title}: the production renderer is unavailable.")
            continue
        if scene.presentation == "text":
            assert scene.content_hash is not None
            fidelity = "illustrative"
            assumptions.append(
                "The author selected a textual presentation instead of "
                "displaying or reconstructing this figure."
            )
            bindings.append(
                FigureProductionBinding(
                    scene_id=scene.id,
                    scene_hash=scene.content_hash,
                    adapter=visual.adapter,
                    adapter_version=adapter.version,
                    template=visual.template,
                    params=binding_params(visual),
                    start_s=scene.narration.start,
                    end_s=scene.narration.end,
                    actions=["Show the author's selected textual presentation."],
                )
            )
            continue
        mode = image_mode(visual.template, dict(visual.params), figure.id) or microscopy_image_mode(
            visual.template, dict(visual.params), figure.id
        )
        image = (
            (visual.template == "figure_callout@1" and visual.params.get("figure_id") == figure.id)
            or (
                visual.template == "image_compare@1"
                and figure.id
                in (visual.params.get("figure_id"), visual.params.get("comparison_id"))
            )
            or (visual.template == NATIVE_TEMPLATE and visual.params.get("figure_id") == figure.id)
        )
        if scene_treatment in {"original", "animate_original"} and not image:
            readiness = "treatment_mismatch"
            missing.append(f"{scene.title}: use the original figure image for this treatment.")
        if (
            image
            and scene_treatment == "original"
            and (mode != "none" or visual.params.get("region") or visual.params.get("callouts"))
        ):
            readiness = "treatment_mismatch"
            missing.append(
                f"{scene.title}: keep the complete image still, without cropping or callouts."
            )
        if image and scene_treatment == "animate_original" and mode != "guided":
            readiness = "treatment_mismatch"
            missing.append(f"{scene.title}: enable guided source-image movement.")
        if scene_treatment == "animate" and (
            image or visual.template in {"title_card@1", "concept_sketch@1"}
        ):
            readiness = "treatment_mismatch"
            missing.append(f"{scene.title}: an image or title does not fulfil reconstruction.")
        dataset_id = visual.params.get("dataset_id")
        dataset = evidence.get(dataset_id) if isinstance(dataset_id, str) else None
        if isinstance(dataset, DatasetEvidence):
            columns: list[object] = [visual.params.get("x"), visual.params.get("y")]
            if visual.template in CHART_TEMPLATES:
                try:
                    categorical, numeric = column_roles(visual.template, dict(visual.params))
                    columns = [*categorical, *numeric]
                except ValueError:
                    columns = [None]
            if all(
                isinstance(c, str) and c in dataset.source.columns for c in columns
            ) and dataset.id in {s.evidence_id for s in scene.sources}:
                datasets.append(dataset)
                if any(not dataset.units.get(str(c)) for c in columns):
                    readiness = "missing_input"
                    missing.append(f"{scene.title}: supply units for the selected dataset columns.")
            else:
                readiness = "missing_input"
                missing.append(f"{scene.title}: bind known dataset columns and cite that dataset.")
        elif template.data == "dataset":
            readiness = "missing_input"
            missing.append(f"{scene.title}: bind source data before reconstructing a chart.")
        actions = (
            ["Show the complete original image throughout."]
            if scene_treatment == "original"
            else [
                "Reveal the original, guide attention through regions, "
                "then return to the whole image."
            ]
            if scene_treatment == "animate_original"
            else [
                ACTION_DESCRIPTIONS.get(visual.template, "Show the supported source-bound visual.")
            ]
        )
        if visual.template == "image_compare@1":
            actions = (
                ["Compare the complete source images with persistent condition labels."]
                if mode == "none"
                else [
                    "Zoom both relative views together, keep full-image overviews visible, "
                    "then return both sources to the whole view."
                ]
            )
            if visual.params.get("registration"):
                actions = [
                    "Reveal a registered display overlay; retain both complete source overviews."
                ]
                assumptions.append(
                    "Registration and physical pixel sizes require review of the cited calibration "
                    "and landmarks; blending is not a difference measurement."
                )
            else:
                assumptions.append(
                    "Shared relative views do not establish spatial registration "
                    "or matched physical scales."
                )
        if visual.template == NATIVE_TEMPLATE:
            actions = [
                "Reveal the whole native TIFF through its declared display window, "
                "guide attention with a relative view while keeping the whole source visible, "
                "then return to the whole source."
            ]
            assumptions.append(
                "The displayed brightness uses a fixed declared window; raw detector values "
                "are unchanged. No physical scale, registration or temporal motion is asserted."
            )
        assert scene.content_hash is not None
        bindings.append(
            FigureProductionBinding(
                scene_id=scene.id,
                scene_hash=scene.content_hash,
                adapter=visual.adapter,
                adapter_version=adapter.version,
                template=visual.template,
                params=binding_params(visual),
                start_s=scene.narration.start,
                end_s=scene.narration.end,
                actions=actions,
            )
        )
    if treatment == "animate" and not text_only:
        if category == "heatmap" and not any(b.template == "heatmap_reveal@1" for b in bindings):
            readiness = "unavailable_capability"
            missing.append(
                "Bind the heatmap template to categorical row/column and value data; "
                "a line chart does not reconstruct a matrix."
            )
        if (category in NUMERIC or (assessment and assessment.needs_source_data)) and not datasets:
            readiness = "missing_input"
            missing.append(
                "Bind verified source data to the quantitative reconstruction; "
                "an image or caption supplies no exact values."
            )
        if category in OBSERVATIONS:
            readiness = "unsupported_request"
            missing.append(
                "Reconstructing observations requires reviewed geometry, segmentation "
                "or time-series assets. Static images cannot establish movement."
            )
        if category in SPECIALIST_RECONSTRUCTIONS:
            readiness = "unavailable_capability"
            missing.append(
                f"A reviewed {category.replace('_', ' ')} reconstruction template or asset "
                "is not available in this release. Use original-image animation instead."
            )
        # A recreation must follow the figure image. Caption or paper text alone turns a
        # figure into a generic diagram, so it is not enough without bound source data.
        if assessment is None and not datasets:
            readiness = "missing_input"
            missing.append(
                "Recreating this figure needs an analysis of the figure image, and none is "
                "recorded (the planning route may not read images). Choose Animate original "
                "image, or plan again with an image-capable route."
            )
        if datasets:
            fidelity = (
                "data_derived"
                if all(d.evidence_label == "recorded_data" for d in datasets)
                else "model_derived"
            )
            assumptions.append(
                "Review the association between each selected dataset and this figure, "
                "including conditions, units and uncertainty."
            )
        else:
            assumptions.append(
                "Geometry and motion are illustrative unless supported by measured "
                "or reviewed model results."
            )
    if assessment and assessment.uncertainty:
        assumptions.append(assessment.uncertainty)
    if category == "mixed":
        assumptions.append(
            "Mixed panels retain this parent figure identity. "
            "Review each scene's panel coverage and sources separately."
        )
    if related and treatment != "exclude":
        assumptions.append(
            "Template support is checked here; worker availability and full render validation "
            "are checked when rendering."
        )
    return seal(
        FigureProposal(
            figure_id=figure.id,
            image_hash=figure.artifact.sha256,
            source=figure.source,
            requested_treatment=requested_treatment,
            proposed_treatment=treatment,
            category=category,
            viewer_goal="; ".join(s.title for s in related)
            or "Present this figure using the author's selected treatment.",
            readiness=readiness,
            fidelity=fidelity,
            sources=list(sources.values()),
            production=bindings,
            missing_inputs=list(dict.fromkeys(missing)),
            assumptions=assumptions,
            alternative="animate_original"
            if treatment == "animate" and readiness != "ready_for_review"
            else None,
        )
    )


def workflow_issues(document: dict[str, Any]) -> list[str]:
    refreshed = refresh_workflow(document)
    workflow = refreshed["storyboard"].get("figure_workflow")
    return [
        f"Figure {p['figure_id']}: {' '.join(p['missing_inputs'])}"
        for p in (workflow or {}).get("proposals", [])
        if p["readiness"] not in {"ready_for_review", "excluded"}
        and not (
            p["readiness"] == "treatment_mismatch"
            and p["requested_treatment"] in {"animate", "animate_original"}
            and p["production"]
        )
    ]
