"""Pure deterministic enforcement of planner evidence and template policy."""

import math
from collections.abc import Callable, Sequence
from typing import Any

from menumotion_agent.adapters.layout import layout_checks, text_fit, tier_settings
from menumotion_agent.adapters.manim_adapter import ACTION_KITS, ManimAdapter

from menumotion_api.planner.contracts import (
    MAX_VIDEO_SECONDS,
    MIN_VIDEO_SECONDS,
    Catalog,
    InstructionReport,
    KeyTopic,
    PlanProposal,
    ProposedLab,
    SimulationGate,
    TemplateInfo,
    ValidatedPlan,
)
from menumotion_api.planner.feedback_lab import OUTPUT_COLUMNS
from menumotion_api.planner.feedback_lab import TEMPLATE as FEEDBACK_TEMPLATE
from menumotion_specs.models import (
    ArtifactRef,
    Check,
    DatasetEvidence,
    EquationEvidence,
    EvidenceItem,
    EvidenceLabel,
    EvidencePack,
    FigureEvidence,
    Issue,
    RenderSpec,
    Timing,
)

# The AI voice speaks about 2.5 words per second (2026-11-18: 661 words took 259 s), and
# each scene then lasts as long as its speech. Narration beyond this rate stretches the
# video past its planned length, so the planner is told to stay near NARRATION_WPS.
NARRATION_WPS = 2.3


def graph_layout_checks(spec: RenderSpec) -> list[Check]:
    """Preflight the single-line title and legend boxes measured by diagram_templates."""
    if spec.template != "network_graph@1":
        return []
    width, height = spec.resolution
    minimum = tier_settings(spec.quality).min_font
    # diagram_templates uses a 16-unit frame, title font 34 and legend scale 0.8.
    font = 34 * 1.81 * width / 1920
    nodes = spec.params.get("nodes", [])
    if not isinstance(nodes, list):
        return []
    labels = [
        f"{i + 1}. {node['label']}"
        for i, node in enumerate(nodes)
        if isinstance(node, dict) and isinstance(node.get("label"), str)
    ]
    return [
        Check(
            code="graph_title_fit",
            passed=text_fit(
                str(spec.params.get("title", "")),
                width * 13.8 / 16,
                height * 0.12,
                font,
                minimum,
                1,
            ),
            message="Graph title must fit one line in its readable column",
        ),
        Check(
            code="graph_legend_fit",
            passed=all(
                text_fit(
                    label, width * 5.5 / 16, height * 0.09, max(minimum, font * 0.8), minimum, 1
                )
                for label in labels
            ),
            message="Graph legend labels must fit one line; use at most 19 characters per label",
        ),
    ]


NARRATION_MAX_WPS = 2.6


def simulation_gate(
    pack: EvidencePack,
    lab: ProposedLab | None,
    *,
    reviewed_model_available: bool = False,
    parameter_table: bool = False,
) -> SimulationGate:
    """Require model provenance and verification before permitting simulation.

    ``parameter_table`` reports whether the manuscript itself has a parameter table;
    it is used only when the lab proposes no parameters of its own."""
    if lab is None or lab.mode not in {"reviewed_simulation", "declarative_simulation"}:
        return SimulationGate(supported=True)
    evidence = {item.id: item for item in pack.items}
    used_ids = {chart.dataset_id for chart in lab.charts}
    used_ids.update(
        param.source
        for param in lab.params
        if param.source is not None and isinstance(evidence.get(param.source), DatasetEvidence)
    )
    used_ids.update(
        ident
        for chapter in lab.chapters
        for ident in chapter.evidence_ids
        if isinstance(evidence.get(ident), DatasetEvidence)
    )
    datasets = [evidence.get(ident) for ident in sorted(used_ids)]
    requirements = (
        ("equations", any(isinstance(item, EquationEvidence) for item in pack.items)),
        (
            "parameter table",
            all(param.source in evidence and (not param.assumed) for param in lab.params)
            if lab.params
            else parameter_table,
        ),
        ("reviewed model code", reviewed_model_available),
        (
            "units and reference-case verification",
            reviewed_model_available
            and all(
                isinstance(item, DatasetEvidence)
                and all(item.units.get(column) for column in item.source.columns)
                for item in datasets
            ),
        ),
    )
    missing = tuple(name for name, satisfied in requirements if not satisfied)
    return SimulationGate(supported=not missing, missing_requirements=missing)


def representable_lab(lab: ProposedLab, valid_charts: set[str]) -> ProposedLab:
    params = [
        param.model_copy(update={"default": min(max(param.default, param.min), param.max)})
        for param in lab.params
        if param.min < param.max
    ]
    bounds = {param.id: param for param in params}
    chapters = []
    for chapter in lab.chapters:
        update: dict[str, Any] = {
            "visible_controls": [c for c in chapter.visible_controls if c in bounds],
            "preset": {
                key: value
                for key, value in chapter.preset.items()
                if key in bounds and bounds[key].min <= value <= bounds[key].max
            },
        }
        if chapter.chart is not None and chapter.chart not in valid_charts:
            update["chart"] = None
            update["unsupported_request"] = (
                chapter.unsupported_request or "The proposed chart had no valid dataset binding."
            )
        chapters.append(chapter.model_copy(update=update))
    return lab.model_copy(
        update={
            "params": params,
            "charts": [chart for chart in lab.charts if chart.id in valid_charts],
            "chapters": chapters,
        }
    )


def _pointer(path: str, key: str | int) -> str:
    return f"{path}/{str(key).replace('~', '~0').replace('/', '~1')}"


def _schema_errors(value: Any, schema: dict[str, Any], path: str) -> list[tuple[str, str]]:
    """Validate only the JSON Schema vocabulary published by the stub catalog."""
    errors: list[tuple[str, str]] = []
    if "anyOf" in schema:
        if not any(not _schema_errors(value, option, path) for option in schema["anyOf"]):
            return [(path, "Value does not match any permitted type.")]
        return []
    kind = schema.get("type")
    matches = {
        "object": isinstance(value, dict),
        "string": isinstance(value, str),
        "number": type(value) is int or type(value) is float and math.isfinite(value),
        "integer": type(value) is int or type(value) is float and value.is_integer(),
        "array": isinstance(value, list),
        "boolean": type(value) is bool,
        "null": value is None,
    }
    if kind is not None and (not matches.get(kind, False)):
        return [(path, f"Expected {kind}.")]
    if "enum" in schema and value not in schema["enum"]:
        errors.append((path, "Value is not in the permitted enumeration."))
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append((_pointer(path, key), "Required parameter is missing."))
        for key, item in value.items():
            child = _pointer(path, key)
            if key in properties:
                errors.extend(_schema_errors(item, properties[key], child))
            elif schema.get("additionalProperties") is False:
                errors.append((child, "Additional parameter is not permitted."))
            elif isinstance(schema.get("additionalProperties"), dict):
                errors.extend(_schema_errors(item, schema["additionalProperties"], child))
    if isinstance(value, (str, list)):
        minimum = "minLength" if isinstance(value, str) else "minItems"
        maximum = "maxLength" if isinstance(value, str) else "maxItems"
        if minimum in schema and len(value) < schema[minimum]:
            errors.append((path, f"Length is below {schema[minimum]}."))
        if maximum in schema and len(value) > schema[maximum]:
            errors.append((path, f"Length exceeds {schema[maximum]}."))
        if isinstance(value, list) and "items" in schema:
            for index, item in enumerate(value):
                errors.extend(_schema_errors(item, schema["items"], _pointer(path, index)))
    if type(value) in (int, float):
        for bound, fails in (
            ("minimum", value < schema.get("minimum", -math.inf)),
            ("maximum", value > schema.get("maximum", math.inf)),
        ):
            if fails:
                errors.append((path, f"Value violates {bound}."))
    return errors


TEXT_ONLY_TEMPLATES = {"title_card@1", "flow_chain@1"}
MAX_TEMPLATE_RUN = 2


def variety(scenes: Sequence[Any], issue: Callable[..., None]) -> None:
    """Warn about slideshow patterns (rich video plan E); never blocks approval."""
    run = 0
    for index, scene in enumerate(scenes):
        same = (
            index > 0
            and scene.template is not None
            and (scene.template == scenes[index - 1].template)
        )
        run = run + 1 if same else 1
        if run == MAX_TEMPLATE_RUN + 1:
            issue(
                "template_repetition",
                f"scenes/{index}/template",
                f"{scene.template} is used more than {MAX_TEMPLATE_RUN} times in a row; "
                "alternate it with a motion or 3D scene.",
                warning=True,
            )
    shots: dict[tuple[Any, ...], int] = {}
    for index, scene in enumerate(scenes):
        if scene.template != "hero_object_closeup@1":
            continue
        params = scene.params or {}
        shot = tuple(params.get(k) for k in ("object", "action", "camera", "view"))
        if shot in shots:
            issue(
                "blender_shot_repeated",
                f"scenes/{index}/params",
                f"Blender shot repeats scene {shots[shot] + 1}; vary the action, camera or view.",
                warning=True,
            )
        shots.setdefault(shot, index)
    text_only = [i for i, s in enumerate(scenes) if s.template in TEXT_ONLY_TEMPLATES]
    for index in text_only[1:]:
        issue(
            "text_only_scene",
            f"scenes/{index}/template",
            "More than one scene shows only text; show this point over a figure or mechanism.",
            warning=True,
        )


def validate_plan(
    proposal: PlanProposal,
    *,
    pack: EvidencePack,
    catalog: Catalog,
    instructions: InstructionReport,
    untrusted_issues: Sequence[Issue] = (),
    reviewed_model_available: bool = False,
    parameter_table: bool = False,
    report_readiness: bool = False,
    key_topics: Sequence[KeyTopic] = (),
) -> ValidatedPlan:
    """Return an independent corrected proposal and all deterministic findings.

    ``ValidatedPlan.simulation`` is the gate for the proposed simulation, or, when no
    simulation was proposed, the readiness of a hypothetical reviewed simulation, so
    every plan reports what a simulator would still need (``report_readiness``)."""
    plan = proposal.model_copy(deep=True)
    evidence = {item.id: item for item in pack.items}
    issues = list(instructions.issues) + list(untrusted_issues)
    gate = simulation_gate(pack, proposal.lab, reviewed_model_available=reviewed_model_available)
    readiness = gate
    if report_readiness and (
        proposal.lab is None
        or proposal.lab.mode
        not in {
            "reviewed_simulation",
            "declarative_simulation",
        }
    ):
        readiness = simulation_gate(
            pack,
            ProposedLab(
                mode="reviewed_simulation",
                template="feedback_delay_lab@1",
                evidence_label="model_output",
                charts=proposal.lab.charts if proposal.lab else [],
            ),
            reviewed_model_available=reviewed_model_available,
            parameter_table=parameter_table,
        )

    def issue(
        code: str, path: str, message: str, *, warning: bool = False, ids: Sequence[str] = ()
    ) -> None:
        issues.append(
            Issue(
                code=code,
                field_path=path,
                message=message,
                severity="warning" if warning else "error",
                evidence_ids=list(ids),
            )
        )

    def references(ids: list[str], path: str, required: str | None = None) -> list[str]:
        kept = []
        for index, ident in enumerate(ids):
            if ident in evidence:
                kept.append(ident)
            else:
                issue(
                    "unknown_evidence",
                    f"{path}/{index}",
                    "Unknown evidence ID removed.",
                    ids=[ident],
                )
        if required and (not kept):
            issue(required, path, "At least one source is required.")
        return kept

    def unique(ids: Sequence[str], path: str) -> None:
        seen: set[str] = set()
        for index, ident in enumerate(ids):
            if ident in seen:
                issue("duplicate_id", f"{path}/{index}/id", "IDs must be unique.")
            seen.add(ident)

    def columns(dataset: DatasetEvidence, values: Any, path: str) -> bool:
        valid = True
        if isinstance(values, dict):
            for key in values:
                valid = columns(dataset, key, _pointer(path, key)) and valid
        elif isinstance(values, list):
            for index, value in enumerate(values):
                valid = columns(dataset, value, f"{path}/{index}") and valid
        elif isinstance(values, str) and values not in dataset.source.columns:
            issue("unknown_column", path, f"Unknown dataset column: {values}.", ids=[dataset.id])
            valid = False
        return valid

    def label(
        current: EvidenceLabel,
        path: str,
        ids: list[str],
        template: TemplateInfo | None,
        bound: EvidenceItem | None = None,
    ) -> EvidenceLabel:
        allowed: tuple[EvidenceLabel, ...] = (
            template.allowed_labels
            if template
            else ("recorded_data", "model_output", "illustration", "ai_illustration")
        )
        bound_label: EvidenceLabel | None = (
            bound.evidence_label if isinstance(bound, (DatasetEvidence, FigureEvidence)) else None
        )
        cited = [evidence[ident] for ident in ids if ident in evidence]
        has_data = any(
            isinstance(item, EquationEvidence)
            or getattr(item, "evidence_label", None) in {"recorded_data", "model_output"}
            for item in cited
        )
        has_recorded = any(
            getattr(item, "evidence_label", None) == "recorded_data" for item in cited
        )
        recorded_ok = (
            template is not None
            and template.chart
            or (isinstance(bound, FigureEvidence) and bound.evidence_label == "recorded_data")
        )
        desired = bound_label or current
        if bound_label is None:
            if desired == "recorded_data" and (not recorded_ok or not has_recorded):
                desired = "model_output" if has_data else "illustration"
            if (
                desired == "model_output"
                and (not has_data)
                and (not isinstance(bound, EquationEvidence))
            ):
                desired = "illustration"
            if desired not in allowed:
                candidates: list[EvidenceLabel] = [
                    "illustration",
                    "model_output",
                    "ai_illustration",
                ]
                desired = next(
                    (
                        value
                        for value in candidates
                        if value in allowed
                        and (
                            value != "model_output"
                            or has_data
                            or isinstance(bound, EquationEvidence)
                        )
                    ),
                    desired,
                )
        if desired != current:
            issue(
                "label_corrected",
                path,
                f"Evidence label corrected to {desired}.",
                warning=True,
                ids=[bound.id] if bound else ids,
            )
        if desired not in allowed or (
            desired == "recorded_data" and (not recorded_ok or not has_recorded)
        ):
            issue(
                "label_conflict",
                path,
                "No allowed label is consistent with the evidence binding.",
                ids=[bound.id] if bound else ids,
            )
        return desired

    unique([scene.id for scene in plan.scenes], "scenes")
    duration = sum(scene.duration_s for scene in plan.scenes)
    if not MIN_VIDEO_SECONDS <= duration <= MAX_VIDEO_SECONDS:
        issue(
            "video_length",
            "scenes",
            f"Video duration must be between {MIN_VIDEO_SECONDS:g} and "
            f"{MAX_VIDEO_SECONDS:g} seconds.",
        )
    variety(plan.scenes, issue)
    if abs(duration - instructions.target_seconds) > instructions.target_seconds * 0.15:
        issue(
            "duration_mismatch",
            "scenes",
            "Duration differs from the requested target by over 15%.",
            warning=True,
        )
    if instructions.target_scenes is not None and len(plan.scenes) != instructions.target_scenes:
        issue(
            "scene_count_mismatch",
            "scenes",
            "Scene count differs from the requested target.",
            warning=True,
        )
    if plan.scenes:
        referenced_figures = {identity for scene in plan.scenes for identity in scene.evidence_ids}
        for identity, treatment in instructions.figure_treatments.items():
            if treatment != "exclude" and identity not in referenced_figures:
                issue(
                    "selected_figure_missing",
                    "scenes",
                    f"Include the selected figure {identity} with its chosen treatment.",
                )
    for index, scene in enumerate(plan.scenes):
        path = f"scenes/{index}"
        if scene.direction is not None and scene.template in {
            None,
            "generated_manim@1",
            "generated_blender@1",
        }:
            ids = references(scene.evidence_ids, f"{path}/evidence_ids", "unsourced_scene")
            for identity, treatment in instructions.figure_treatments.items():
                if treatment == "exclude" and identity in ids:
                    issue(
                        "figure_excluded", path, f"Figure {identity} was excluded from the video."
                    )
            plan.scenes[index] = scene.model_copy(
                update={"evidence_ids": ids, "evidence_label": "illustration"}
            )
            continue
        words = len(scene.narration.split())
        if words > scene.duration_s * NARRATION_MAX_WPS:
            issue(
                "narration_too_long",
                f"{path}/narration",
                f"Narration has {words} words but the scene lasts {scene.duration_s:g} s; "
                f"keep it near {math.floor(scene.duration_s * NARRATION_WPS)} words or the "
                "voice will stretch the video.",
                warning=True,
            )
        shown = (
            {scene.params.get("figure_id")}
            if isinstance(scene.params.get("figure_id"), str)
            else set()
        )
        if scene.template == "image_compare@1" and isinstance(
            scene.params.get("comparison_id"), str
        ):
            shown.add(scene.params["comparison_id"])
        if scene.sketch:
            shown.update(obj.figure_id for obj in scene.sketch.objects if obj.figure_id)
        for identity, treatment in instructions.figure_treatments.items():
            referenced = identity in scene.evidence_ids or identity in shown
            if (
                treatment in {"original", "animate_original"}
                and scene.template == "figure_callout@1"
                and scene.params.get("figure_id") == identity
                and "motion" not in scene.params
            ):
                scene = scene.model_copy(
                    update={
                        "params": {
                            **scene.params,
                            "motion": "none" if treatment == "original" else "guided",
                        }
                    }
                )
            if treatment == "exclude" and referenced:
                issue("figure_excluded", path, f"Figure {identity} was excluded from the video.")
            elif (
                referenced
                and treatment in {"original", "enhance", "animate_original"}
                and identity not in shown
                and not scene.unsupported_request
            ):
                issue(
                    "figure_source_required",
                    path,
                    f"Use the original source image for figure {identity}.",
                )
            elif treatment == "animate" and identity in shown and not scene.unsupported_request:
                issue(
                    "figure_recreation_required",
                    path,
                    f"Recreate figure {identity}; a source-image shot does not fulfil this choice.",
                )
            elif (
                treatment == "animate_original"
                and identity in shown
                and scene.template
                in {
                    "figure_callout@1",
                    "image_compare@1",
                    "native_microscopy@1",
                }
                and (
                    not (scene.params.get("focus") or scene.params.get("registration"))
                    if scene.template in {"image_compare@1", "native_microscopy@1"}
                    else scene.params.get("motion") != "guided"
                )
            ):
                issue(
                    "figure_image_motion_required",
                    path,
                    f"Enable guided original-image animation for figure {identity}.",
                )
            elif (
                treatment == "animate"
                and referenced
                and scene.template == "title_card@1"
                and not scene.unsupported_request
            ):
                issue(
                    "figure_recreation_required",
                    path,
                    f"Use a supported animation for figure {identity}, not a title card.",
                )
            elif (
                treatment in {"original", "enhance"}
                and identity in shown
                and scene.template
                in {
                    "figure_callout@1",
                    "image_compare@1",
                    "native_microscopy@1",
                }
                and (
                    scene.params.get("focus")
                    or scene.params.get("registration")
                    or scene.params.get("region")
                    or scene.params.get("callouts")
                    or scene.params.get("motion") == "guided"
                )
            ):
                issue(
                    "original_figure_modified",
                    path,
                    f"Keep figure {identity} whole without focus regions or callouts.",
                )
        scene = scene.model_copy(
            update={"evidence_ids": references(scene.evidence_ids, f"{path}/evidence_ids")}
        )
        template = catalog.get(scene.template) if scene.template else None
        if scene.template and (template is None or template.surface != "video"):
            unsupported = f"Video template {scene.template} is unavailable."
            scene = scene.model_copy(
                update={
                    "unsupported_request": unsupported,
                    "template": None,
                    "params": {},
                    "nearest_alternative": "figure_callout@1"
                    if any(isinstance(item, FigureEvidence) for item in pack.items)
                    else "title_card@1",
                }
            )
            template = None
            issue(
                "unsupported_template",
                f"{path}/template",
                unsupported,
                warning=True,
            )
        if scene.template is None and (not scene.unsupported_request):
            issue(
                "unsupported_without_reason",
                f"{path}/unsupported_request",
                "An unsupported scene requires an explanation.",
            )
        if scene.nearest_alternative:
            alternative = catalog.get(scene.nearest_alternative)
            if alternative is None or alternative.surface != "video":
                scene = scene.model_copy(update={"nearest_alternative": None})
                issue(
                    "unsupported_template",
                    f"{path}/nearest_alternative",
                    "Unavailable alternative cleared.",
                    warning=True,
                )
        if scene.sketch:
            for obj in scene.sketch.objects:
                if obj.figure_id and (
                    obj.figure_id not in scene.evidence_ids
                    or not isinstance(evidence.get(obj.figure_id), FigureEvidence)
                ):
                    issue(
                        "sketch_figure_binding",
                        f"{path}/sketch/objects/{obj.id}",
                        "A sketch figure must cite an available source figure in this scene.",
                    )
        bound: EvidenceItem | None = None
        if template:
            param_errors = list(
                _schema_errors(scene.params, template.params_schema, f"{path}/params")
            )
            for pointer, message in param_errors:
                issue("invalid_params", pointer, message)
            if template.adapter == "manim" and not param_errors:
                adapter = ManimAdapter()
                runtime_template = next(
                    (t for t in adapter.catalog() if t.name == template.name), None
                )
                spec = RenderSpec(
                    adapter="manim",
                    adapter_version=adapter.version,
                    template=template.name,
                    params=scene.params,
                    inputs=[],
                    quality="still",
                    resolution=[960, 540],
                    timing=Timing(fps=30, frames=1),
                    alpha=False,
                    seed=42,
                )
                # Same checks as a render: an action kit's own label and timing rules plus
                # the shared layout rules. Without the kit's rules a cargo label too wide
                # for its box passed planning and stopped the final render (2026-11-18).
                checks = (
                    [
                        *(
                            ACTION_KITS[template.name]().checks(spec)
                            if template.name in ACTION_KITS
                            else []
                        ),
                        *layout_checks(spec),
                        *graph_layout_checks(spec),
                    ]
                    if runtime_template and runtime_template.params_schema == template.params_schema
                    else []
                )
                for check in checks:
                    if not check.passed:
                        issue(
                            "render_layout",
                            f"{path}/params",
                            f"{scene.title}: {check.code}: {check.message}",
                        )
            if template.name == "cargo_transport@1" and not param_errors:
                from menumotion_agent.adapters.cargo_actions import CargoPlan, source_errors
                from pydantic import ValidationError

                try:
                    action_plan = CargoPlan.model_validate(scene.params)
                    for message in source_errors(action_plan, scene.evidence_ids, scene.narration):
                        issue("action_source_binding", f"{path}/params", message)
                except ValidationError as error:
                    issue("invalid_action_plan", f"{path}/params", str(error).splitlines()[0])
            if template.name == "equation_explain@1" and not param_errors:
                from menumotion_agent.adapters.equation_actions import (
                    EquationPlan,
                    narration_errors,
                    term_errors,
                )
                from pydantic import ValidationError

                try:
                    equation_plan = EquationPlan.model_validate(scene.params)
                    cited_equation = evidence.get(equation_plan.equation_id)
                    messages = narration_errors(equation_plan, scene.narration)
                    if isinstance(cited_equation, EquationEvidence):
                        messages += term_errors(equation_plan, cited_equation.expression)
                    for message in messages:
                        issue("action_source_binding", f"{path}/params", message)
                except ValidationError as error:
                    issue("invalid_action_plan", f"{path}/params", str(error).splitlines()[0])
            if template.name == "linear_model_explain@1" and not param_errors:
                from menumotion_agent.adapters.linear_model_actions import ModelPlan
                from menumotion_agent.adapters.linear_model_actions import (
                    source_errors as model_errors,
                )

                try:
                    model_plan = ModelPlan.model_validate(scene.params)
                    equation = evidence.get(model_plan.equation_id)
                    if isinstance(equation, EquationEvidence):
                        for message in model_errors(
                            model_plan, equation.expression, scene.narration
                        ):
                            issue("action_source_binding", f"{path}/params", message)
                except ValueError as error:
                    issue("invalid_action_plan", f"{path}/params", str(error).splitlines()[0])
            if template.name == "pipeline_trace@1" and not param_errors:
                from menumotion_agent.adapters.pipeline_actions import PipelinePlan
                from menumotion_agent.adapters.pipeline_actions import (
                    source_errors as pipeline_source_errors,
                )
                from pydantic import ValidationError

                try:
                    pipeline_plan = PipelinePlan.model_validate(scene.params)
                    for message in pipeline_source_errors(
                        pipeline_plan, scene.evidence_ids, scene.narration
                    ):
                        issue("action_source_binding", f"{path}/params", message)
                except ValidationError as error:
                    details = "; ".join(
                        f"{'/'.join(str(part) for part in item['loc']) or '/'}: {item['msg']}"
                        for item in error.errors(include_input=False, include_url=False)[:6]
                    )
                    issue("invalid_action_plan", f"{path}/params", details[:1000])
            if template.name == "image_compare@1" and not param_errors:
                from menumotion_agent.adapters.image_compare import (
                    Comparison,
                )
                from menumotion_agent.adapters.image_compare import (
                    validate_plan as compare_checks,
                )

                try:
                    comparison = Comparison.model_validate(scene.params)
                    for key in ("figure_id", "comparison_id"):
                        identity = getattr(comparison, key)
                        if (
                            not isinstance(evidence.get(identity), FigureEvidence)
                            or identity not in scene.evidence_ids
                        ):
                            issue(
                                "comparison_source",
                                f"{path}/params/{key}",
                                "Both comparison inputs must cite accepted figure evidence.",
                            )
                    if comparison.registration is not None:
                        from menumotion_agent.adapters.registered_overlay import (
                            source_errors as registration_errors,
                        )

                        for message in registration_errors(
                            comparison.registration, set(scene.evidence_ids)
                        ):
                            issue("comparison_registration_source", f"{path}/params", message)
                    first, second = (
                        evidence.get(comparison.figure_id),
                        evidence.get(comparison.comparison_id),
                    )
                    if (
                        isinstance(first, FigureEvidence)
                        and isinstance(second, FigureEvidence)
                        and first.evidence_label != second.evidence_label
                    ):
                        issue(
                            "comparison_evidence_labels",
                            f"{path}/params",
                            "Mixed evidence kinds require separate labelled scenes.",
                        )
                    spec = RenderSpec(
                        adapter="manim",
                        adapter_version="planning",
                        template=template.name,
                        params=scene.params,
                        inputs=[],
                        quality="still",
                        resolution=[960, 540],
                        timing=Timing(fps=30, frames=1),
                        alpha=False,
                        seed=42,
                    )
                    for message in compare_checks(spec, scene.narration):
                        issue("image_comparison", f"{path}/params", message)
                except ValueError as error:
                    issue("image_comparison", f"{path}/params", str(error).splitlines()[0])
            if template.name == "native_microscopy@1" and not param_errors:
                from menumotion_agent.adapters.native_microscopy import (
                    MicroscopyBinding,
                )
                from menumotion_agent.adapters.native_microscopy import (
                    validate_plan as microscopy_checks,
                )

                try:
                    microscopy_binding = MicroscopyBinding.model_validate(scene.params)
                    micro_figure = evidence.get(microscopy_binding.figure_id)
                    if (
                        not isinstance(micro_figure, FigureEvidence)
                        or microscopy_binding.figure_id not in scene.evidence_ids
                    ):
                        issue(
                            "microscopy_source",
                            f"{path}/params/figure_id",
                            "Native microscopy must cite an accepted figure source.",
                        )
                    elif micro_figure.artifact.sha256 != microscopy_binding.source_sha256:
                        issue(
                            "microscopy_source",
                            f"{path}/params/source_sha256",
                            "Native microscopy must bind the cited figure artifact hash.",
                        )
                    spec = RenderSpec(
                        adapter="manim",
                        adapter_version="planning",
                        template=template.name,
                        params=scene.params,
                        inputs=[
                            ArtifactRef(name="source", sha256=microscopy_binding.source_sha256)
                        ],
                        quality="still",
                        resolution=[960, 540],
                        timing=Timing(fps=30, frames=1),
                        alpha=False,
                        seed=42,
                    )
                    for message in microscopy_checks(spec, scene.narration):
                        issue("native_microscopy", f"{path}/params", message)
                except ValueError as error:
                    issue("native_microscopy", f"{path}/params", str(error).splitlines()[0])
            from menumotion_agent.adapters.priority_charts import TEMPLATES as PRIORITY_CHARTS

            if template.name in PRIORITY_CHARTS and not param_errors:
                from menumotion_agent.adapters.priority_charts import action_errors

                try:
                    spec = RenderSpec(
                        adapter="matplotlib",
                        adapter_version="planning",
                        template=template.name,
                        params=scene.params,
                        inputs=[],
                        quality="still",
                        resolution=[960, 540],
                        timing=Timing(fps=30, frames=1),
                        alpha=False,
                        seed=42,
                    )
                    for message in action_errors(spec, scene.narration):
                        issue("invalid_chart_actions", f"{path}/params/actions", message)
                except ValueError as error:
                    issue(
                        "invalid_chart_actions",
                        f"{path}/params/actions",
                        str(error).splitlines()[0],
                    )
            binding = {
                "dataset": ("dataset_id", DatasetEvidence),
                "figure": ("figure_id", FigureEvidence),
                "equation": ("equation_id", EquationEvidence),
            }.get(template.data)
            if binding:
                key, expected = binding
                ident = scene.params.get(key)
                item = evidence.get(ident) if isinstance(ident, str) else None
                if not isinstance(item, expected):
                    issue(
                        "wrong_evidence_kind",
                        f"{path}/params/{key}",
                        f"Binding requires {template.data} evidence.",
                        ids=[ident] if isinstance(ident, str) else [],
                    )
                else:
                    bound = item
                    if isinstance(item, DatasetEvidence):
                        if item.id not in scene.evidence_ids:
                            scene.evidence_ids.append(item.id)
                        for column_key in ("x", "y", "value", "group_by", "band", "filter"):
                            if column_key in scene.params:
                                columns(
                                    item, scene.params[column_key], f"{path}/params/{column_key}"
                                )
                        if template.name in PRIORITY_CHARTS and not param_errors:
                            from menumotion_agent.adapters.priority_charts import column_roles

                            try:
                                categorical, numeric = column_roles(template.name, scene.params)
                                for name in categorical + numeric:
                                    columns(item, name, f"{path}/params")
                            except ValueError:
                                pass  # The typed action check above already reports this.
        if not scene.evidence_ids:
            issue("unsourced_scene", f"{path}/evidence_ids", "Every scene requires a source.")
        scene = scene.model_copy(
            update={
                "evidence_label": label(
                    scene.evidence_label,
                    f"{path}/evidence_label",
                    scene.evidence_ids,
                    template,
                    bound,
                )
            }
        )
        plan.scenes[index] = scene
    lab = plan.lab
    if lab is not None:
        original_template = catalog.get(lab.template)
        if (
            original_template is None
            or original_template.surface != "lab"
            or original_template.lab_mode != lab.mode
        ):
            issue("lab_template_mode", "lab/template", "Lab template must match the lab mode.")
        if not instructions.lab_requested:
            issue(
                "lab_not_requested",
                "lab",
                "A lab was proposed despite the author opting out.",
                warning=True,
            )
        unique([param.id for param in lab.params], "lab/params")
        unique([chart.id for chart in lab.charts], "lab/charts")
        unique([chapter.id for chapter in lab.chapters], "lab/chapters")
        for index, param in enumerate(lab.params):
            path = f"lab/params/{index}"
            if not param.min < param.max or not param.min <= param.default <= param.max:
                issue("invalid_bounds", path, "Bounds must increase and contain the default.")
            if param.source not in evidence and (param.source is not None or not param.assumed):
                source = param.source
                param = param.model_copy(update={"source": None, "assumed": True})
                issue(
                    "assumed_parameter",
                    f"{path}/source",
                    "Unsourced parameter marked assumed.",
                    warning=True,
                    ids=[source] if source else [],
                )
            lab.params[index] = param
        valid_charts = {}
        for index, chart in enumerate(lab.charts):
            path = f"lab/charts/{index}"
            dataset_item = evidence.get(chart.dataset_id)
            if not isinstance(dataset_item, DatasetEvidence):
                issue(
                    "wrong_evidence_kind",
                    f"{path}/dataset_id",
                    "Chart requires dataset evidence.",
                    ids=[chart.dataset_id],
                )
            else:
                if (
                    lab.mode == "reviewed_simulation"
                    and lab.template == FEEDBACK_TEMPLATE
                    and gate.supported
                ):
                    # This binding supplies model outputs; the dataset still supplies provenance.
                    if chart.x in OUTPUT_COLUMNS and all(y in OUTPUT_COLUMNS for y in chart.y):
                        valid_charts[chart.id] = dataset_item
                        continue
                x_valid = columns(dataset_item, chart.x, f"{path}/x")
                y_valid = columns(dataset_item, chart.y, f"{path}/y")
                if x_valid and y_valid:
                    valid_charts[chart.id] = dataset_item
        removed_param_ids: set[str] = set()
        if lab.mode == "data_explorer" and valid_charts:
            explorer_columns = {
                column for dataset in valid_charts.values() for column in dataset.source.columns
            }
            kept_params = []
            for index, param in enumerate(lab.params):
                if param.id not in explorer_columns:
                    issue(
                        "unknown_filter_column",
                        f"lab/params/{index}/id",
                        f"Data-explorer control must name a dataset column: {param.id}.",
                        warning=True,
                    )
                    removed_param_ids.add(param.id)
                else:
                    kept_params.append(param)
            lab = lab.model_copy(update={"params": kept_params})
        bounds = {param.id: param for param in lab.params}
        for index, chapter in enumerate(lab.chapters):
            path = f"lab/chapters/{index}"
            chapter = chapter.model_copy(
                update={
                    "evidence_ids": references(
                        chapter.evidence_ids, f"{path}/evidence_ids", "unsourced_chapter"
                    ),
                    "visible_controls": [
                        control
                        for control in chapter.visible_controls
                        if control not in removed_param_ids
                    ],
                    "preset": {
                        key: value
                        for key, value in chapter.preset.items()
                        if key not in removed_param_ids
                    },
                }
            )
            if chapter.chart is not None and chapter.chart not in valid_charts:
                issue("unknown_chart", f"{path}/chart", "Chapter must refer to a valid lab chart.")
            if chapter.chart is None and (not chapter.unsupported_request):
                # A text-only chapter (limits, summary) is normal; say so instead of
                # blocking approval on a missing technical reason (owner, 2026-11-12).
                chapter = chapter.model_copy(
                    update={
                        "unsupported_request": "Text-only chapter: it explains "
                        "this part in words, without an interactive chart."
                    }
                )
            for control_index, control in enumerate(chapter.visible_controls):
                if control not in bounds:
                    issue(
                        "invalid_preset",
                        f"{path}/visible_controls/{control_index}",
                        "Unknown parameter control.",
                    )
            for key, value in chapter.preset.items():
                if key not in bounds or not bounds[key].min <= value <= bounds[key].max:
                    issue(
                        "invalid_preset",
                        _pointer(f"{path}/preset", key),
                        "Preset parameter is unknown or outside bounds.",
                    )
            lab.chapters[index] = chapter
        requested_gate = gate
        if instructions.simulation_requested and gate.supported:
            requested_gate = simulation_gate(
                pack,
                lab.model_copy(update={"mode": "reviewed_simulation"}),
                reviewed_model_available=reviewed_model_available,
            )
        if not requested_gate.supported:
            issue(
                "insufficient_model_definition",
                "lab/mode",
                "Simulation requires "
                + ", ".join(requested_gate.missing_requirements)
                + "; provide these requirements to enable a verified simulation. "
                "Using a data explorer.",
                warning=True,
            )
        if not gate.supported:
            lab = lab.model_copy(
                update={
                    "mode": "data_explorer",
                    "template": "csv_explorer@1",
                    "params": [],
                    "charts": [chart for chart in lab.charts if chart.id in valid_charts],
                }
            )
            for index, chapter in enumerate(lab.chapters):
                chapter = chapter.model_copy(update={"visible_controls": [], "preset": {}})
                if chapter.chart is not None and chapter.chart not in valid_charts:
                    chapter = chapter.model_copy(
                        update={
                            "chart": None,
                            "unsupported_request": "The chart has no valid dataset binding.",
                        }
                    )
                lab.chapters[index] = chapter
            if not valid_charts and any(isinstance(item, DatasetEvidence) for item in pack.items):
                issue(
                    "lab_without_data",
                    "lab/charts",
                    "The downgraded data explorer needs a valid chart.",
                )
        lab_template = catalog.get(lab.template)
        if (
            lab_template is None
            or lab_template.surface != "lab"
            or lab_template.lab_mode != lab.mode
        ):
            issue("lab_template_mode", "lab/template", "Lab template must match the lab mode.")
            lab_template = None
        dataset_labels = {item.evidence_label for item in valid_charts.values()}
        if dataset_labels:
            desired_lab: EvidenceLabel = (
                next(iter(dataset_labels)) if len(dataset_labels) == 1 else "model_output"
            )
            if lab.evidence_label != desired_lab:
                issue(
                    "label_corrected",
                    "lab/evidence_label",
                    f"Lab label corrected to {desired_lab}.",
                    warning=True,
                    ids=[item.id for item in valid_charts.values()],
                )
                lab = lab.model_copy(update={"evidence_label": desired_lab})
            if lab_template and lab.evidence_label not in lab_template.allowed_labels:
                issue(
                    "label_conflict",
                    "lab/evidence_label",
                    "Dataset label is forbidden by lab template.",
                )
        elif lab_template and lab.evidence_label not in lab_template.allowed_labels:
            lab = lab.model_copy(update={"evidence_label": lab_template.allowed_labels[0]})
            issue(
                "label_corrected",
                "lab/evidence_label",
                "Lab label corrected to the template label.",
                warning=True,
            )
        for index, chapter in enumerate(lab.chapters):
            chapter = chapter.model_copy(
                update={
                    "evidence_label": label(
                        chapter.evidence_label,
                        f"lab/chapters/{index}/evidence_label",
                        chapter.evidence_ids,
                        lab_template,
                        valid_charts.get(chapter.chart or ""),
                    )
                }
            )
            lab.chapters[index] = chapter
        # Keep the draft representable in the shared contract: errors above stay as
        # blocking issues for the author, but items the LabSpec cannot hold are removed.
        lab = representable_lab(lab, set(valid_charts))
        plan = plan.model_copy(update={"lab": lab})
    elif instructions.simulation_requested:
        requested_gate = simulation_gate(
            pack,
            ProposedLab(
                mode="reviewed_simulation",
                template="feedback_delay_lab@1",
                evidence_label="model_output",
            ),
            reviewed_model_available=reviewed_model_available,
        )
        if not requested_gate.supported:
            issue(
                "insufficient_model_definition",
                "lab",
                "Simulation requires "
                + ", ".join(requested_gate.missing_requirements)
                + "; provide these requirements to enable a verified simulation.",
                warning=True,
            )
    for index, section in enumerate(plan.page.sections):
        section = section.model_copy(
            update={
                "evidence_ids": references(
                    section.evidence_ids, f"page/sections/{index}/evidence_ids"
                )
            }
        )
        plan.page.sections[index] = section
    key_claims = {identity for topic in key_topics for identity in topic.claim_ids}
    if key_claims:
        cited_items = [
            (f"scenes/{index}/evidence_ids", item.evidence_ids)
            for index, item in enumerate(plan.scenes)
        ]
        if plan.lab is not None:
            cited_items += [
                (f"lab/chapters/{index}/evidence_ids", item.evidence_ids)
                for index, item in enumerate(plan.lab.chapters)
            ]
        for path, cited in cited_items:
            if not key_claims & set(cited):
                issues.append(
                    Issue(
                        code="off_topic_citation",
                        severity="warning",
                        message="Cites none of the shortlisted key claims; check that the "
                        "item explains a central finding or limitation.",
                        field_path=path,
                    )
                )
    if (
        (instructions.lab_requested or plan.lab is not None)
        and not readiness.supported
        and not any(finding.code == "insufficient_model_definition" for finding in issues)
    ):
        issues.append(
            Issue(
                code="insufficient_model_definition",
                severity="info",
                message="A CSV does not imply a simulator: a reviewed simulation would need "
                + ", ".join(readiness.missing_requirements)
                + ". The lab stays a data explorer over the supplied rows.",
                field_path="lab/mode",
            )
        )
    deduplicated: dict[tuple[str, str, str], Issue] = {}
    severity_rank = {"info": 0, "warning": 1, "error": 2, "critical": 3}
    for finding in issues:
        issue_key = (finding.code, finding.field_path, finding.message)
        previous = deduplicated.get(issue_key)
        if previous is None or severity_rank[finding.severity] > severity_rank[previous.severity]:
            deduplicated[issue_key] = finding
    result_issues = tuple(deduplicated.values())
    return ValidatedPlan(
        plan=plan,
        issues=result_issues,
        simulation=readiness,
        blocking=any(item.severity in {"error", "critical"} for item in result_issues),
    )
