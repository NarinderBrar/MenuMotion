"""Static adapter catalog until adapters publish their own capabilities."""

from typing import Any

from menumotion_api.planner.contracts import Catalog, LabMode, TemplateInfo
from menumotion_specs.models import AdapterName, EvidenceLabel


def _object(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def stub_catalog() -> Catalog:
    """Return fresh, deterministic template metadata; no adapters execute here."""
    string = {"type": "string"}
    band = {"type": "array", "items": string, "minItems": 2, "maxItems": 2}
    dataset = {"dataset_id": string, "x": string}
    # One y column per scene (matches the shared contract fixture); series via group_by.
    y = string
    single_y = string
    entries: list[TemplateInfo] = []

    def add(
        name: str,
        adapter: AdapterName,
        data: str,
        labels: tuple[EvidenceLabel, ...],
        properties: dict[str, Any],
        required: tuple[str, ...],
        description: str,
        frame: str,
        *,
        chart: bool = False,
        lab_mode: LabMode | None = None,
    ) -> None:
        entries.append(
            TemplateInfo.model_validate(
                {
                    "name": name,
                    "adapter": adapter,
                    "surface": "lab" if lab_mode else "video",
                    "data": data,
                    "allowed_labels": labels,
                    "params_schema": _object(properties, required),
                    "description": description,
                    "representative_frame": frame,
                    "chart": chart,
                    "lab_mode": lab_mode,
                    "status": "stub",
                }
            )
        )

    add(
        "title_card@1",
        "manim",
        "none",
        ("illustration",),
        {
            "title": {**string, "minLength": 1, "maxLength": 120},
            "subtitle": {**string, "maxLength": 160},
        },
        ("title",),
        "Introduce a topic with a title and optional subtitle.",
        "Finished title and subtitle, fully visible.",
    )
    add(
        "concept_sketch@1",
        "manim",
        "none",
        ("illustration",),
        {
            "title": {**string, "minLength": 1, "maxLength": 120},
            "shot": {**string, "maxLength": 200},
            "elements": {
                "type": "array",
                "items": {**string, "minLength": 1, "maxLength": 40},
                "minItems": 1,
                "maxItems": 6,
            },
            "camera": {**string, "maxLength": 40},
        },
        ("title", "shot", "elements"),
        "Storyboard a planned 3D shot with labelled sketch elements.",
        "Complete concept sketch; 3D comes later.",
    )
    add(
        "stage_sequence@1",
        "manim",
        "none",
        ("illustration",),
        {
            "title": {**string, "maxLength": 100},
            "stages": {
                "type": "array",
                "items": {**string, "minLength": 1, "maxLength": 60},
                "minItems": 2,
                "maxItems": 6,
            },
        },
        ("stages",),
        "Show a step-by-step process as numbered stages from left to right.",
        "Every numbered stage and arrow visible.",
    )
    add(
        "flow_chain@1",
        "manim",
        "none",
        ("illustration",),
        {"items": {"type": "array", "items": string, "minItems": 2, "maxItems": 6}},
        ("items",),
        "Show an ordered chain of concepts.",
        "Complete chain with every item visible.",
    )
    add(
        "figure_callout@1",
        "manim",
        "figure",
        ("recorded_data", "model_output", "illustration"),
        {
            "figure_id": string,
            "region": {
                "description": "Normalized [left, top, width, height] of the highlighted area",
                "type": "array",
                "minItems": 4,
                "maxItems": 4,
                "items": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "callouts": {"type": "array", "items": string, "maxItems": 4},
        },
        ("figure_id",),
        "Highlight a supplied figure with callouts.",
        "Author figure with all callouts and the selected region visible.",
    )
    add(
        "equation_build@1",
        "manim",
        "equation",
        ("model_output", "illustration"),
        {"equation_id": string},
        ("equation_id",),
        "Build a supplied equation step by step.",
        "Fully assembled equation with all terms visible.",
    )
    scalar = {"anyOf": [string, {"type": "number"}]}
    add(
        "line_reveal@1",
        "matplotlib",
        "dataset",
        ("recorded_data", "model_output"),
        {
            **dataset,
            "y": y,
            "group_by": string,
            "band": band,
            "filter": {
                "type": "object",
                "additionalProperties": {
                    "anyOf": [string, {"type": "number"}, {"type": "array", "items": scalar}]
                },
            },
            "reveal": {"enum": ["left_to_right", "by_series"]},
        },
        ("dataset_id", "x", "y"),
        "Reveal lines drawn from dataset columns.",
        "Fully drawn chart using real CSV values.",
        chart=True,
    )
    add(
        "scatter_fit@1",
        "matplotlib",
        "dataset",
        ("recorded_data", "model_output"),
        {**dataset, "y": single_y, "fit": {"enum": ["none", "linear", "saturating"]}, "band": band},
        ("dataset_id", "x", "y", "fit"),
        "Plot dataset points with an optional fit.",
        "All source points and the selected fit visible.",
        chart=True,
    )
    add(
        "lab_replay@1",
        "threejs",
        "dataset",
        ("model_output",),
        {**dataset, "y": single_y, "group_by": string},
        ("dataset_id", "x", "y"),
        "Replay model output in a spatial view.",
        "Mid-replay view of the model output.",
    )
    add(
        "hero_object_closeup@1",
        "blender",
        "none",
        ("illustration", "ai_illustration"),
        {
            "object": {"enum": ["tube_motor", "janus_sphere"]},
            "camera": {"enum": ["static", "dolly_in", "orbit"]},
            "bubbles": {"type": "number", "minimum": 0, "maximum": 1},
        },
        ("object",),
        "Illustrate a scientific object in a close view.",
        "Mid-shot view with the entire hero object in focus.",
    )
    for name, data, labels, mode, chart, description, frame in (
        (
            "csv_explorer@1",
            "dataset",
            ("recorded_data", "model_output"),
            "data_explorer",
            True,
            "Explore supplied dataset columns.",
            "Complete chart of supplied dataset values.",
        ),
        (
            "precomputed_sweep@1",
            "dataset",
            ("model_output",),
            "precomputed_sweep",
            True,
            "Explore precomputed model sweeps.",
            "Complete chart of precomputed model values.",
        ),
        (
            "generated_lab@1",
            "equation",
            ("model_output",),
            "generated_module",
            False,
            "Build a generated interactive illustration from cited equations.",
            "Interactive generated lab with locked model outputs.",
        ),
        (
            "feedback_delay_lab@1",
            "none",
            ("model_output",),
            "reviewed_simulation",
            False,
            "Explore the reviewed Gaussian feedback model only when its code-owned gate passes. "
            "Controls use core IDs such as positionDelayTicks, headingDelayTicks, headingNoiseRad "
            "(radians), efferenceCopy (0/1), and trials (2–512). Charts use timeS versus "
            "feedbackMsdUm2/yokedMsdUm2 or feedbackSurvival/yokedSurvival. "
            "Chart dataset_id remains a provenance dataset; "
            "displayed values are seeded model outputs.",
            "Reference-case model state and controls.",
        ),
    ):
        # Validation keeps the table compact while checking the literal-valued fields.
        entries.append(
            TemplateInfo.model_validate(
                {
                    "name": name,
                    "adapter": "threejs",
                    "surface": "lab",
                    "data": data,
                    "allowed_labels": labels,
                    "lab_mode": mode,
                    "chart": chart,
                    "params_schema": _object({}),
                    "description": description,
                    "representative_frame": frame,
                    "status": (
                        "implemented"
                        if name in {"feedback_delay_lab@1", "generated_lab@1"}
                        else "stub"
                    ),
                }
            )
        )
    from menumotion_agent.adapters.sandbox import get_adapter
    from menumotion_agent.adapters.sdk import catalog_entries

    video = catalog_entries(get_adapter(name) for name in ("manim", "matplotlib", "blender"))
    return Catalog(
        version="catalog-production-v2",
        templates=tuple(TemplateInfo.model_validate(item) for item in video)
        + tuple(item for item in entries if item.surface == "lab"),
    )
