"""Version 1 durable contracts. Template-specific rules belong to adapter catalogs."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, model_validator

type JsonValue = None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]

SCHEMA_VERSION: Literal["1.0.0"] = "1.0.0"
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
Text = Annotated[str, Field(min_length=1)]
Hash = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Template = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*@[1-9][0-9]*$")]
NonNegative = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]
EvidenceLabel = Literal["recorded_data", "model_output", "illustration", "ai_illustration"]
FigureTreatment = Literal["exclude", "animate", "animate_original", "enhance", "original"]
ScientificVisualKind = Literal[
    "unclassified",
    "spatial_3d",
    "mechanism_2d",
    "equation",
    "quantitative_plot",
    "network",
    "observation",
    "mixed",
    "microscopy",
    "scientific_imaging",
    "apparatus",
    "pipeline",
    "structure_3d",
    "spatial_field",
    "heatmap",
    "signal",
    "table",
    "geographic",
    "image_comparison",
]
FigureReadiness = Literal[
    "ready_for_review",
    "excluded",
    "missing_input",
    "unavailable_capability",
    "unsupported_request",
    "treatment_mismatch",
]
FigureFidelity = Literal["source_preserving", "data_derived", "model_derived", "illustrative"]
AdapterName = Literal[
    "matplotlib",
    "manim",
    "manim_code",
    "threejs",
    "blender",
    "blender_code",
    "blender_asset",
    "compositor",
]
Pool = Literal["cpu", "gpu"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Document(Contract):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION


class HashedDocument(Document):
    content_hash: Hash | None = None


class Issue(Contract):
    code: Identifier
    severity: Literal["info", "warning", "error", "critical"]
    message: Text
    field_path: str = ""
    evidence_ids: list[Identifier] = Field(default_factory=list)


class Check(Contract):
    code: Identifier
    passed: bool
    message: Text
    severity: Literal["info", "warning", "error", "critical"] = "error"


class Estimate(Contract):
    seconds: NonNegative
    frames: Annotated[int, Field(ge=0)]
    pool: Pool
    cost_usd: NonNegative


class ArtifactRef(Contract):
    name: Identifier
    sha256: Hash
    visibility: Literal["private", "public"] = "private"


class PageAnchor(Contract):
    kind: Literal["page"] = "page"
    artifact_hash: Hash
    page: Annotated[int, Field(ge=1)]
    quote: Text


class RowFilter(Contract):
    """Keep only rows whose `column` holds one of `values` (exact text match)."""

    column: Text
    values: Annotated[list[Text], Field(min_length=1, max_length=50)]


class DatasetAnchor(Contract):
    kind: Literal["dataset"] = "dataset"
    dataset_hash: Hash
    columns: Annotated[list[Text], Field(min_length=1)]
    # One file may hold several kinds of rows (measured and interpolated). Omitted when
    # unset, so documents without a filter keep their existing content hashes.
    row_filter: RowFilter | None = Field(default=None, exclude_if=lambda value: value is None)


class ClaimEvidence(Contract):
    kind: Literal["claim"] = "claim"
    id: Identifier
    statement: Text
    evidence_label: EvidenceLabel
    source: PageAnchor
    quote_verified: bool = False


class FigureEvidence(Contract):
    kind: Literal["figure"] = "figure"
    id: Identifier
    caption: Text
    evidence_label: EvidenceLabel
    source: PageAnchor
    artifact: ArtifactRef


class EquationEvidence(Contract):
    kind: Literal["equation"] = "equation"
    id: Identifier
    expression: Text
    source: PageAnchor


class DatasetEvidence(Contract):
    kind: Literal["dataset"] = "dataset"
    id: Identifier
    description: Text
    evidence_label: Literal["recorded_data", "model_output"]
    source: DatasetAnchor
    units: dict[str, Text]

    @model_validator(mode="after")
    def columns_have_units(self) -> Self:
        if set(self.units) != set(self.source.columns):
            raise ValueError(
                "Every dataset column must have an explicit unit (1 for dimensionless)"
            )
        return self


EvidenceItem = Annotated[
    ClaimEvidence | FigureEvidence | EquationEvidence | DatasetEvidence, Field(discriminator="kind")
]


class EvidencePack(HashedDocument):
    items: list[EvidenceItem]
    unresolved: list[Issue] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_ids(self) -> Self:
        ensure_unique([item.id for item in self.items], "evidence")
        return self


class Finding(Contract):
    text: Text
    evidence_ids: Annotated[list[Identifier], Field(min_length=1)]


class ResearchBrief(HashedDocument):
    problem: Text
    method: Text
    findings: list[Finding]
    limitations: list[Text]
    unresolved_questions: list[Text] = Field(default_factory=list)


class SourceRef(Contract):
    evidence_id: Identifier
    anchor: Annotated[PageAnchor | DatasetAnchor, Field(discriminator="kind")]


class Narration(Contract):
    source: Literal["voiceover", "script", "silent"]
    start: NonNegative
    end: Positive
    text: str

    @model_validator(mode="after")
    def positive_duration(self) -> Self:
        if self.end <= self.start:
            raise ValueError("Narration end must be after start")
        return self


class StyleGuide(Contract):
    background: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
    foreground: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
    palette: Annotated[
        list[Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]], Field(min_length=2, max_length=6)
    ]
    font: Literal["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"]
    direction: Annotated[str, Field(min_length=1, max_length=1600)]


class CodeFallback(Contract):
    adapter: Literal["manim", "matplotlib", "blender"]
    template: Template
    params: dict[str, JsonValue]
    results_ref: ArtifactRef | None = None


class FigureInventoryItem(Contract):
    id: Identifier
    figure_id: Identifier
    kind: Literal["panel", "object", "arrow", "label", "axis", "scale", "colour", "process"]
    description: Annotated[str, Field(min_length=1, max_length=800)]


class FigureCoverage(Contract):
    item_id: Identifier
    status: Literal["shown", "adapted", "omitted"]
    reason: Annotated[str, Field(max_length=800)] = ""

    @model_validator(mode="after")
    def explained(self) -> Self:
        if self.status != "shown" and not self.reason.strip():
            raise ValueError("Adaptations and omissions require a reason")
        return self


AssetUnit = Literal["nm", "um", "mm", "m"]


class AssetPart(Contract):
    """A named mesh part; the builder must create one mesh object with this name."""

    name: Identifier
    role: Annotated[str, Field(min_length=1, max_length=200)]
    material: Identifier


class GeometryRequirement(Contract):
    """One measurable check on the built asset (plan Phase 7, adapted from 3DCodeFactory
    P11: measure live geometry, never trust names or comments in the source)."""

    id: Identifier
    kind: Literal["part_present", "dimension", "opening", "material"]
    part: Identifier
    axis: Literal["x", "y", "z"] = "z"
    measure: Literal["length", "outer_diameter", "inner_diameter", "wall_thickness"] | None = None
    value: Annotated[float, Field(gt=0, le=1e6)] | None = None
    tolerance: Annotated[float, Field(ge=0, le=1)] = 0.15
    material: Identifier | None = None
    # Evidence the value comes from; empty means illustrative, never source-derived.
    evidence_ids: Annotated[list[Identifier], Field(max_length=8)] = Field(default_factory=list)

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.kind == "dimension" and (self.measure is None or self.value is None):
            raise ValueError("A dimension requirement needs a measure and a value")
        if self.kind == "material" and self.material is None:
            raise ValueError("A material requirement names the expected material")
        return self


class AssetSpec(Contract):
    id: Identifier
    subject: Annotated[str, Field(min_length=1, max_length=200)]
    kind: Literal["mechanical", "organic", "molecular", "schematic"]
    status: Literal["source_derived", "computed", "illustrative"]
    unit: AssetUnit
    parts: Annotated[list[AssetPart], Field(min_length=1, max_length=16)]
    requirements: Annotated[list[GeometryRequirement], Field(min_length=1, max_length=16)]
    sources: Annotated[list[Identifier], Field(max_length=16)] = Field(default_factory=list)
    missing: Annotated[list[Annotated[str, Field(max_length=400)]], Field(max_length=8)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def consistent(self) -> Self:
        names = [part.name for part in self.parts]
        ensure_unique(names, "asset part")
        ensure_unique([r.id for r in self.requirements], "geometry requirement")
        if any(r.part not in names for r in self.requirements):
            raise ValueError("Requirements must name a declared part")
        if self.status == "source_derived" and not any(r.evidence_ids for r in self.requirements):
            raise ValueError("A source-derived asset needs at least one cited requirement")
        return self


class GeometryMeasurement(Contract):
    requirement_id: Identifier
    status: Literal["pass", "fail", "insufficient_evidence"]
    observed: float | None = None
    expected: float | None = None
    note: Annotated[str, Field(max_length=400)] = ""


class GeometryReport(Contract):
    """Deterministic measurements of the exported asset itself, bound to its hash."""

    asset_sha256: Hash
    unit: AssetUnit
    parts: Annotated[list[Identifier], Field(max_length=64)]
    size: Annotated[list[NonNegative], Field(min_length=3, max_length=3)]
    triangles: Annotated[int, Field(ge=0)]
    part_materials: dict[Identifier, Identifier] = Field(default_factory=dict)
    measurements: Annotated[list[GeometryMeasurement], Field(max_length=16)]
    complete: bool
    passed: bool


class AssetRecord(Contract):
    """A project asset built once and reused by several scenes (plan Phase 7)."""

    id: Identifier
    identity: Hash
    spec: AssetSpec
    status: Literal["ready", "failed"]
    builder_version: Annotated[str, Field(min_length=1, max_length=200)]
    glb: ArtifactRef | None = Field(default=None, exclude_if=lambda v: v is None)
    source: ArtifactRef | None = Field(default=None, exclude_if=lambda v: v is None)
    report: GeometryReport | None = Field(default=None, exclude_if=lambda v: v is None)
    views: Annotated[list[ArtifactRef], Field(max_length=4)] = Field(default_factory=list)
    request_ids: Annotated[list[str], Field(max_length=8)] = Field(default_factory=list)
    scenes: Annotated[list[Identifier], Field(max_length=64)] = Field(default_factory=list)
    reason: Annotated[str, Field(max_length=1600)] = ""


class Atom(Contract):
    element: Annotated[str, Field(pattern=r"^[A-Z][a-z]?$")]
    # Coordinates in the asset unit, copied from a structure file; never generated.
    x: Annotated[float, Field(ge=-1e5, le=1e5)]
    y: Annotated[float, Field(ge=-1e5, le=1e5)]
    z: Annotated[float, Field(ge=-1e5, le=1e5)]


class AssetBuildSpec(Contract):
    """Sandbox build request: checked builder code, or deterministic coordinates."""

    asset: AssetSpec
    code: Annotated[str, Field(min_length=1, max_length=65536)] | None = None
    code_hash: Hash | None = None
    atoms: Annotated[list[Atom], Field(max_length=2000)] = Field(default_factory=list)
    # Bonds only as the source file states them (for example PDB CONECT records).
    bonds: Annotated[
        list[Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=2, max_length=2)]],
        Field(max_length=4000),
    ] = Field(default_factory=list)

    @model_validator(mode="after")
    def one_source(self) -> Self:
        if (self.code is None) == (not self.atoms):
            raise ValueError("Provide builder code or coordinates, not both")
        if (self.code is None) != (self.code_hash is None):
            raise ValueError("Builder code needs its hash")
        if any(max(pair) >= len(self.atoms) or pair[0] == pair[1] for pair in self.bonds):
            raise ValueError("Bonds must join two listed atoms")
        return self


class AssetInstance(Contract):
    """A scene's reference to an immutable asset; the harness stages exactly this file."""

    asset_id: Identifier
    identity: Hash
    glb: ArtifactRef
    parts: Annotated[list[Identifier], Field(min_length=1, max_length=16)]


class CodeScene(Contract):
    adapter: Literal["manim_code", "blender_code"] = Field(
        default="manim_code", exclude_if=lambda v: v == "manim_code"
    )
    code: Annotated[str, Field(min_length=1, max_length=65536)]
    code_hash: Hash
    facts: Annotated[
        list[Annotated[str, Field(max_length=8000)]], Field(min_length=1, max_length=64)
    ]
    duration_s: Annotated[float, Field(ge=1, le=120)]
    style: StyleGuide
    fallback: CodeFallback
    attempts: Annotated[int, Field(ge=1, le=5)]
    request_ids: Annotated[list[str], Field(max_length=12)] = Field(default_factory=list)
    inventory: Annotated[list[FigureInventoryItem], Field(max_length=96)] = Field(
        default_factory=list
    )
    coverage: Annotated[list[FigureCoverage], Field(max_length=96)] = Field(default_factory=list)
    qa_notes: Annotated[list[str], Field(max_length=12)] = Field(default_factory=list)
    render_style: Literal["shaded", "realistic"] = "shaded"
    # Absent unless a reusable asset is used, preserving historical code hashes.
    assets: Annotated[list[AssetInstance], Field(max_length=4)] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )


class Visual(Contract):
    adapter: AdapterName
    template: Template
    params: dict[str, JsonValue] = Field(default_factory=dict)
    results_ref: ArtifactRef | None = None


class Overlay(Contract):
    kind: Literal["text", "flow_chain", "caption", "citation"]
    items: Annotated[list[Text], Field(min_length=1)]
    at: NonNegative


class GenerationAttempt(Contract):
    attempt: Annotated[int, Field(ge=1, le=5)]
    outcome: Literal["static_rejected", "render_failed", "qa_rejected", "accepted"]
    seconds: NonNegative
    render_seconds: NonNegative = 0
    issues: Annotated[list[str], Field(max_length=20)] = Field(default_factory=list)
    frames: Annotated[list[ArtifactRef], Field(max_length=4)] = Field(default_factory=list)
    source: ArtifactRef | None = Field(default=None, exclude_if=lambda v: v is None)
    preview: ArtifactRef | None = Field(default=None, exclude_if=lambda v: v is None)


class GenerationRecord(Contract):
    route: Literal["generated", "fallback", "template"]
    attempts: Annotated[int, Field(ge=0, le=5)]
    adapter: Literal["manim_code", "blender_code"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    render_style: Literal["shaded", "realistic"] = Field(
        default="shaded", exclude_if=lambda v: v == "shaded"
    )
    reason: Annotated[str, Field(max_length=1600)] = ""
    request_ids: Annotated[list[str], Field(max_length=24)] = Field(default_factory=list)
    qa_notes: Annotated[list[str], Field(max_length=12)] = Field(default_factory=list)
    inventory: Annotated[list[FigureInventoryItem], Field(max_length=96)] = Field(
        default_factory=list
    )
    coverage: Annotated[list[FigureCoverage], Field(max_length=96)] = Field(default_factory=list)
    # Newer scenes keep the source-figure inventory in a stored JSON file and leave
    # `inventory` empty, so a fully generated storyboard fits its size limit (2026-11-20).
    inventory_ref: ArtifactRef | None = Field(default=None, exclude_if=lambda v: v is None)
    history: Annotated[list[GenerationAttempt], Field(max_length=5)] = Field(default_factory=list)
    review_status: Literal["passed", "needs_review", "unavailable"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    selected_attempt: Annotated[int, Field(ge=1, le=5)] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    render_hash: Hash | None = Field(default=None, exclude_if=lambda v: v is None)
    preview: ArtifactRef | None = Field(default=None, exclude_if=lambda v: v is None)


class SceneDirection(Contract):
    """Content-based production intent for a custom shot, independent of templates."""

    renderer: Literal["manim", "blender_workbench", "blender_cycles"]
    renderer_reason: Annotated[str, Field(min_length=1, max_length=400)]
    three_d_fit: Annotated[int, Field(ge=0, le=3)]
    visual_intent: Annotated[str, Field(min_length=1, max_length=1200)]
    objects: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=20)]
    motion: Annotated[str, Field(min_length=1, max_length=1200)]
    camera: Annotated[str, Field(min_length=1, max_length=400)]


class SceneSpec(HashedDocument):
    id: Identifier
    title: Text
    evidence_label: EvidenceLabel
    narration: Narration
    sources: list[SourceRef]
    visual: Visual | None
    overlays: list[Overlay] = Field(default_factory=list)
    unresolved: list[Issue] = Field(default_factory=list)
    generation: GenerationRecord | None = Field(default=None, exclude_if=lambda v: v is None)
    direction: SceneDirection | None = Field(default=None, exclude_if=lambda v: v is None)
    # Author selection of an exact alternative, bound to visual, intent, and science.
    alternative_choice: Hash | None = Field(default=None, exclude_if=lambda v: v is None)
    presentation: Literal["text", "manim", "blender_shaded", "blender_realistic"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    versions: dict[Literal["text", "manim", "blender_shaded", "blender_realistic"], ArtifactRef] = (
        Field(default_factory=dict, max_length=4, exclude_if=lambda v: not v)
    )

    @model_validator(mode="after")
    def valid_scene(self) -> Self:
        duration = self.narration.end - self.narration.start
        if any(overlay.at >= duration for overlay in self.overlays):
            raise ValueError("Overlay time must be inside the scene")
        if self.visual is None and not self.unresolved:
            raise ValueError("An unsupported visual must include an unresolved issue")
        return self


class FigureAssessment(Contract):
    figure_id: Identifier
    kind: ScientificVisualKind
    renderer: Literal["blender", "manim", "matplotlib", "source_image"]
    reason: Annotated[str, Field(min_length=1, max_length=600)]
    visible_objects: list[str] = Field(default_factory=list, max_length=20)
    required_actions: list[str] = Field(default_factory=list, max_length=12)
    uncertainty: str = Field(default="", max_length=600)
    needs_source_data: bool = False


class FigureProductionBinding(Contract):
    scene_id: Identifier
    scene_hash: Hash
    adapter: AdapterName
    adapter_version: Text
    template: Template
    params: dict[str, JsonValue]
    start_s: NonNegative
    end_s: Positive
    actions: list[Text]


class FigureProposal(HashedDocument):
    figure_id: Identifier
    image_hash: Hash
    source: PageAnchor
    requested_treatment: FigureTreatment
    proposed_treatment: FigureTreatment
    category: ScientificVisualKind
    viewer_goal: Text
    readiness: FigureReadiness
    fidelity: FigureFidelity
    sources: list[SourceRef]
    production: list[FigureProductionBinding]
    missing_inputs: list[Text]
    assumptions: list[Text]
    alternative: FigureTreatment | None = None


class FigureWorkflow(Contract):
    version: Literal["figure-workflow-v1"] = "figure-workflow-v1"
    choices: dict[Identifier, FigureTreatment]
    assessments: list[FigureAssessment] = Field(default_factory=list)
    proposals: list[FigureProposal] = Field(default_factory=list)


class StoryboardSpec(HashedDocument):
    scenes: Annotated[list[SceneSpec], Field(min_length=1)]
    # Absence must serialize exactly as before, preserving historical hashes.
    figure_workflow: FigureWorkflow | None = Field(default=None, exclude_if=lambda v: v is None)
    style_guide: StyleGuide | None = Field(default=None, exclude_if=lambda v: v is None)
    production_style: Literal["basic", "detailed"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    assets: Annotated[list[AssetRecord], Field(max_length=8)] = Field(
        default_factory=list, exclude_if=lambda v: not v
    )

    @model_validator(mode="after")
    def ordered_timeline(self) -> Self:
        ensure_unique([scene.id for scene in self.scenes], "scene")
        previous_end = 0.0
        for scene in self.scenes:
            if scene.narration.start < previous_end:
                raise ValueError("Scene timings must be ordered and cannot overlap")
            previous_end = scene.narration.end
        return self


class Parameter(Contract):
    id: Identifier
    label: Text
    unit: Text
    min: float
    max: float
    default: float
    source: Identifier | None
    assumed: bool = False

    @model_validator(mode="after")
    def valid_bounds_and_provenance(self) -> Self:
        if not self.min < self.max or not self.min <= self.default <= self.max:
            raise ValueError("Parameter bounds must increase and contain the default")
        if self.source is None and not self.assumed:
            raise ValueError("A parameter without a source must be marked assumed")
        return self


class ChartSpec(Contract):
    id: Identifier
    title: Text
    dataset_id: Identifier
    x: Text
    y: Annotated[list[Text], Field(min_length=1)]


class ReferenceCase(Contract):
    params: dict[str, float]
    metric: Text
    expected: float
    tolerance: NonNegative
    source: Text


Widget = Literal["slider", "number", "stepper", "toggle", "select", "drag_point"]


class LabControl(Contract):
    widget: Widget
    step: PositiveFloat | None = None
    options: Annotated[list[float], Field(max_length=32)] = Field(default_factory=list)


class LabOutput(Contract):
    id: Identifier
    label: Text
    unit: Text
    expression: Annotated[str, Field(min_length=1, max_length=2000)]
    equation_id: Identifier


class GeneratedLabModule(Contract):
    code: Annotated[str, Field(min_length=1, max_length=131072)]
    code_hash: Hash
    controls: dict[Identifier, LabControl]
    outputs: Annotated[list[LabOutput], Field(min_length=1, max_length=16)]
    attempts: Annotated[int, Field(ge=1, le=4)]
    qa_notes: Annotated[list[str], Field(max_length=12)] = Field(default_factory=list)


class LabChapterSpec(HashedDocument):
    id: Identifier
    title: Text
    viewer_goal: Text
    preset: dict[str, float]
    visible_controls: list[Identifier]
    chart: Identifier | None
    takeaway: Text
    evidence_label: EvidenceLabel
    sources: list[SourceRef]
    unresolved: list[Issue] = Field(default_factory=list)

    @model_validator(mode="after")
    def unsupported_chart_has_issue(self) -> Self:
        if self.chart is None and not self.unresolved:
            raise ValueError("A chapter without a chart must include an unresolved issue")
        return self


class LabSpec(HashedDocument):
    mode: Literal[
        "data_explorer",
        "reviewed_simulation",
        "declarative_simulation",
        "precomputed_sweep",
        "generated_module",
    ]
    template: Template
    model_version: Text | None
    evidence_label: EvidenceLabel
    params: list[Parameter]
    constants: dict[str, float] = Field(default_factory=dict)
    seed: Annotated[int, Field(ge=0, le=4294967295)]
    chapters: list[LabChapterSpec]
    charts: list[ChartSpec]
    assumptions: list[Text]
    reference_cases: list[ReferenceCase]
    module: GeneratedLabModule | None = Field(default=None, exclude_if=lambda v: v is None)
    # How the generated-lab stage decided this lab (generated, fell back, no equations).
    generation: GenerationRecord | None = Field(default=None, exclude_if=lambda v: v is None)

    @model_validator(mode="after")
    def coherent_lab(self) -> Self:
        ensure_unique([param.id for param in self.params], "parameter")
        ensure_unique([chapter.id for chapter in self.chapters], "chapter")
        ensure_unique([chart.id for chart in self.charts], "chart")
        if self.mode in {
            "reviewed_simulation",
            "declarative_simulation",
            "generated_module",
        }:
            if self.model_version is None or not self.reference_cases:
                raise ValueError("A simulation requires a model version and reference cases")
            if self.evidence_label != "model_output":
                raise ValueError("Simulation results must be labelled model_output")
        if self.mode == "generated_module" and self.module is None:
            raise ValueError("A generated lab requires a module")
        if self.mode != "generated_module" and self.module is not None:
            raise ValueError("A module requires generated_module mode")
        bounds = {param.id: param for param in self.params}
        chart_ids = {chart.id for chart in self.charts}
        if self.module is not None:
            if not set(self.module.controls) <= bounds.keys():
                raise ValueError("Module refers to an unknown control")
            for control_id, control in self.module.controls.items():
                param = bounds[control_id]
                if control.widget == "select" and (
                    not control.options
                    or any(not param.min <= option <= param.max for option in control.options)
                ):
                    raise ValueError("Select options must lie within parameter bounds")
                if control.widget == "toggle" and (param.min != 0 or param.max != 1):
                    raise ValueError("Toggle requires 0/1 bounds")
        for chapter in self.chapters:
            if not set(chapter.visible_controls) <= bounds.keys():
                raise ValueError("Chapter refers to an unknown control")
            if chapter.chart is not None and chapter.chart not in chart_ids:
                raise ValueError("Chapter refers to an unknown chart")
            for key, value in chapter.preset.items():
                if key not in bounds or not bounds[key].min <= value <= bounds[key].max:
                    raise ValueError("Chapter preset is unknown or out of bounds")
        return self


class Author(Contract):
    name: Text
    affiliation: Text | None = None


class Citation(Contract):
    id: Identifier
    text: Text
    url: Text | None = None


class License(Contract):
    artifact_hash: Hash
    name: Text
    attribution: Text


class PageSection(Contract):
    kind: Literal["abstract", "text", "video", "lab", "figure"]
    title: Text
    text: str = ""
    evidence_ids: list[Identifier] = Field(default_factory=list)
    artifact: ArtifactRef | None = None


class PublicFile(ArtifactRef):
    visibility: Literal["public"] = "public"


class PageSpec(HashedDocument):
    title: Text
    authors: Annotated[list[Author], Field(min_length=1)]
    status: Literal["synthetic_fixture", "preprint", "peer_reviewed", "unreviewed"]
    sections: list[PageSection]
    citations: list[Citation]
    licenses: list[License]
    public_files: list[PublicFile]

    @model_validator(mode="after")
    def unique_citations(self) -> Self:
        ensure_unique([citation.id for citation in self.citations], "citation")
        return self


class Timing(Contract):
    fps: Annotated[int, Field(ge=1, le=120)]
    frames: Annotated[int, Field(ge=1)]


class RenderSpec(Document):
    adapter: AdapterName
    adapter_version: Text
    template: Template
    params: dict[str, JsonValue]
    inputs: list[ArtifactRef]
    timing: Timing
    # storyboard: generated scenes sampled at one frame per ~5 s (owner, 2026-11-20).
    quality: Literal["still", "storyboard", "preview", "final"]
    resolution: Annotated[
        list[Annotated[int, Field(ge=1, le=8192)]], Field(min_length=2, max_length=2)
    ]
    alpha: bool
    seed: Annotated[int, Field(ge=0, le=4294967295)]
    results_ref: ArtifactRef | None = None


class JobEnvelope(RenderSpec):
    job_id: Identifier
    attempt_id: Identifier
    project_id: Identifier
    revision: Annotated[int, Field(ge=1)]


class ProjectSpec(HashedDocument):
    project_id: Identifier
    revision: Annotated[int, Field(ge=1)]
    parent_hash: Hash | None = None
    brief: ResearchBrief
    evidence: EvidencePack
    storyboard: StoryboardSpec
    lab: LabSpec | None
    page: PageSpec

    @model_validator(mode="after")
    def valid_evidence_references(self) -> Self:
        evidence = {item.id: item for item in self.evidence.items}
        workflow = self.storyboard.figure_workflow
        if workflow is not None:
            figures = {
                key: item for key, item in evidence.items() if isinstance(item, FigureEvidence)
            }
            if set(workflow.choices) != set(figures):
                raise ValueError("Figure workflow choices must cover the revision's figures")
            ensure_unique([a.figure_id for a in workflow.assessments], "figure assessment")
            ensure_unique([p.figure_id for p in workflow.proposals], "figure proposal")
            if {p.figure_id for p in workflow.proposals} != set(figures):
                raise ValueError("Figure proposals must cover the revision's source figures")
            if any(a.figure_id not in figures for a in workflow.assessments):
                raise ValueError("Figure assessments must refer to source figures")
            for proposal in workflow.proposals:
                figure = figures.get(proposal.figure_id)
                if figure is None or (proposal.image_hash, proposal.source) != (
                    figure.artifact.sha256,
                    figure.source,
                ):
                    raise ValueError("Figure proposal must match its immutable source")
                if proposal.requested_treatment != workflow.choices[proposal.figure_id]:
                    raise ValueError("Figure proposal must retain the author's treatment")
                for source in proposal.sources:
                    if (
                        source.evidence_id not in evidence
                        or source.anchor != evidence[source.evidence_id].source
                    ):
                        raise ValueError("Figure proposal source must match its evidence anchor")
        for finding in self.brief.findings:
            for evidence_id in finding.evidence_ids:
                if evidence_id not in evidence or not isinstance(
                    evidence[evidence_id], ClaimEvidence
                ):
                    raise ValueError("Findings must refer to known claim evidence")
        sources = [source for scene in self.storyboard.scenes for source in scene.sources]
        if self.lab is not None:
            sources += [source for chapter in self.lab.chapters for source in chapter.sources]
            for param in self.lab.params:
                if param.source is not None and param.source not in evidence:
                    raise ValueError("Parameter refers to unknown evidence")
            for chart in self.lab.charts:
                dataset = evidence.get(chart.dataset_id)
                if not isinstance(dataset, DatasetEvidence):
                    raise ValueError("Chart must refer to a known dataset")
                if not {chart.x, *chart.y} <= set(dataset.source.columns):
                    raise ValueError("Chart refers to an unknown dataset column")
        for source in sources:
            item = evidence.get(source.evidence_id)
            if item is None or source.anchor != item.source:
                raise ValueError("Source must match the anchor of its evidence item")
        for section in self.page.sections:
            if not set(section.evidence_ids) <= evidence.keys():
                raise ValueError("Page section refers to unknown evidence")
        return self


def ensure_unique(values: list[str], kind: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"Duplicate {kind} IDs")


DOCUMENTS: list[type[BaseModel]] = [
    CodeScene,
    StyleGuide,
    ResearchBrief,
    EvidencePack,
    SceneSpec,
    StoryboardSpec,
    LabSpec,
    LabChapterSpec,
    PageSpec,
    ProjectSpec,
    JobEnvelope,
    RenderSpec,
    Issue,
    Estimate,
    Check,
]
