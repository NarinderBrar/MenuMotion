"""Shared Task 3.3 planner contracts.

The model proposes a compact plan that names evidence IDs, catalog templates and
dataset columns only. Code owns quotes, anchors, hashes, labels policy and the
final shared ``SceneSpec``/``LabSpec``/``PageSpec`` documents.
"""

from typing import Annotated, Any, Literal

from pydantic import Field

from menumotion_api.intake_figures import FigureTreatment
from menumotion_api.llm.types import ClosedModel, content_hash
from menumotion_api.planner.animatic import MotionSketch
from menumotion_api.planner.coverage import CoverageClaim
from menumotion_specs.models import AdapterName, EvidenceLabel, Issue, SceneDirection

CATALOG_VERSION = "catalog-stub-v1"
# D7 default (Implementation_Plan §3): pilot videos are 60–180 s.
MIN_VIDEO_SECONDS = 60.0
MAX_VIDEO_SECONDS = 480.0  # owner decision 2026-11-15 (was 180 s pilot, D7)

Ident = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
TemplateName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*@[1-9][0-9]*$")]
ShortText = Annotated[str, Field(min_length=1, max_length=400)]
LongText = Annotated[str, Field(min_length=1, max_length=4000)]
# Modes the template planner may propose. generated_module labs come only from the
# generated-lab stage (planner/generated_lab.py), which also builds their module.
PlannedLabMode = Literal[
    "data_explorer", "reviewed_simulation", "declarative_simulation", "precomputed_sweep"
]
LabMode = PlannedLabMode | Literal["generated_module"]


# ---------------------------------------------------------------- catalog (3.3.1)


class TemplateInfo(ClosedModel):
    """One adapter template as published to prompts and validators.

    ``params_schema`` is a closed JSON Schema (``additionalProperties: false``).
    ``data`` names the evidence binding the template needs:
      - ``dataset``: params carry ``dataset_id``, ``x`` and ``y`` (list) naming
        a ``DatasetEvidence`` item and its columns; values are plotted from rows.
      - ``figure``: params carry ``figure_id`` naming a ``FigureEvidence`` item.
      - ``equation``: params carry ``equation_id`` naming an ``EquationEvidence``.
      - ``none``: no evidence binding (titles, diagrams, illustrations).
    ``allowed_labels`` is the closed set of scene/lab labels the template may carry.
    Only templates with ``chart=True`` may show ``recorded_data``.
    """

    name: TemplateName
    adapter: AdapterName
    surface: Literal["video", "lab"]
    description: ShortText
    params_schema: dict[str, Any]
    data: Literal["none", "dataset", "figure", "equation"]
    chart: bool = False
    allowed_labels: tuple[EvidenceLabel, ...] = Field(min_length=1)
    lab_mode: LabMode | None = None  # set for surface == "lab"
    representative_frame: ShortText
    status: Literal["stub", "implemented"] = "stub"


class Catalog(ClosedModel):
    version: str = CATALOG_VERSION
    templates: tuple[TemplateInfo, ...]

    def get(self, name: str) -> TemplateInfo | None:
        return next((item for item in self.templates if item.name == name), None)

    def prompt_listing(self) -> list[dict[str, Any]]:
        """Deterministic, prompt-safe listing (sorted by name)."""
        return [
            item.model_dump(mode="json", exclude={"status"})
            for item in sorted(self.templates, key=lambda item: item.name)
        ]

    def digest(self) -> str:
        return content_hash({"version": self.version, "templates": self.prompt_listing()})


# ---------------------------------------------------------------- instructions


class FigureRequest(ClosedModel):
    """One figure the author asked for, in their own words (plan 3.12)."""

    figure: str = Field(min_length=1, max_length=40)
    # 3d: a 3D animation; 2d: a 2D animation (chart, diagram or both, decided by the
    # planner from the text); unspecified: the author named no style.
    style: Literal["3d", "2d", "unspecified"]
    text: str = Field(max_length=1200)


class InstructionReport(ClosedModel):
    """Parsed author instructions (untrusted). Produced by ``planner.instructions``."""

    video_text: str = ""
    requested_renderer: Literal["manim", "blender_workbench", "blender_cycles"] | None = None
    lab_text: str = ""
    target_seconds: float = Field(ge=MIN_VIDEO_SECONDS, le=MAX_VIDEO_SECONDS)
    requested_seconds: float | None = None  # as written, before D7 clamping
    target_scenes: int | None = Field(default=None, ge=1, le=40)
    lab_requested: bool = True
    requested_lab_mode: PlannedLabMode | None = None
    simulation_requested: bool = False
    figure_requests: tuple[FigureRequest, ...] = ()
    figure_treatments: dict[str, FigureTreatment] = Field(default_factory=dict)
    # Research elements the author asked to leave out (planner.coverage); omitted from
    # dumps when empty so earlier reports serialize unchanged.
    omitted_elements: tuple[str, ...] = Field(default=(), exclude_if=lambda value: not value)
    issues: tuple[Issue, ...] = ()  # e.g. instruction_overreach, length_clamped


# ---------------------------------------------------------------- model proposal (3.3.2)


class ProposedScene(ClosedModel):
    id: Ident
    title: ShortText
    evidence_label: EvidenceLabel
    narration: LongText
    duration_s: float = Field(gt=0, le=MAX_VIDEO_SECONDS)
    evidence_ids: list[Ident] = Field(max_length=16)
    template: TemplateName | None
    params: dict[str, Any] = Field(default_factory=dict)
    unsupported_request: ShortText | None = None
    nearest_alternative: TemplateName | None = None
    sketch: MotionSketch | None = None
    # Detailed storyboards: the renderer the director chose for this scene's generated
    # code, why, and how much the content gains from 3D (0-3). Owner, 2026-11-20.
    renderer: Literal["manim", "blender_workbench", "blender_cycles"] | None = None
    renderer_reason: ShortText | None = None
    three_d_fit: int = Field(default=0, ge=0, le=3)
    direction: SceneDirection | None = None


class ProposedParameter(ClosedModel):
    id: Ident
    label: ShortText
    unit: ShortText
    min: float
    max: float
    default: float
    source: Ident | None
    assumed: bool = False


class ProposedChart(ClosedModel):
    id: Ident
    title: ShortText
    dataset_id: Ident
    x: ShortText
    y: list[ShortText] = Field(min_length=1, max_length=8)


class ProposedChapter(ClosedModel):
    id: Ident
    title: ShortText
    viewer_goal: ShortText
    preset: dict[str, float] = Field(default_factory=dict)
    visible_controls: list[Ident] = Field(default_factory=list)
    chart: Ident | None
    takeaway: LongText
    evidence_label: EvidenceLabel
    evidence_ids: list[Ident] = Field(max_length=16)
    unsupported_request: ShortText | None = None


class ProposedLab(ClosedModel):
    mode: PlannedLabMode
    template: TemplateName
    evidence_label: EvidenceLabel
    params: list[ProposedParameter] = Field(default_factory=list, max_length=32)
    charts: list[ProposedChart] = Field(default_factory=list, max_length=32)
    chapters: list[ProposedChapter] = Field(default_factory=list, max_length=24)
    assumptions: list[ShortText] = Field(default_factory=list, max_length=32)


class ProposedSection(ClosedModel):
    kind: Literal["abstract", "text", "video", "lab", "figure"]
    title: ShortText
    text: str = Field(default="", max_length=4000)
    evidence_ids: list[Ident] = Field(default_factory=list, max_length=32)


class ProposedPage(ClosedModel):
    title: ShortText
    sections: list[ProposedSection] = Field(min_length=1, max_length=24)


class PlanProposal(ClosedModel):
    scenes: list[ProposedScene] = Field(min_length=1, max_length=40)
    lab: ProposedLab | None
    page: ProposedPage
    notes: list[ShortText] = Field(default_factory=list, max_length=16)
    # Untrusted research-coverage claims; planner.coverage checks them (Phase B).
    coverage: list[CoverageClaim] = Field(default_factory=list, max_length=12)


# ---------------------------------------------------------------- validation (3.3.3–3.3.5)


class SimulationGate(ClosedModel):
    """Result of "a CSV does not imply a simulator"."""

    supported: bool
    missing_requirements: tuple[str, ...] = ()


class ValidatedPlan(ClosedModel):
    """Proposal after deterministic enforcement.

    ``plan`` may differ from the model output: forbidden labels are corrected,
    unknown templates become unsupported scenes, simulations are downgraded to
    ``data_explorer`` with ``missing_requirements``. Every change is an ``Issue``.
    """

    plan: PlanProposal
    issues: tuple[Issue, ...]
    simulation: SimulationGate
    blocking: bool  # any error/critical issue that must be fixed before approval


# ---------------------------------------------------------------- per-stage outputs (3.3.6)
# One combined proposal is produced by three bounded calls that share the same
# cacheable prefix: scenes first, then the lab and the page given the scene outline.


class KeyTopic(ClosedModel):
    """One topic a viewer must understand, with the few claims that state it."""

    id: Ident
    title: ShortText
    kind: Literal["question", "method", "result", "limitation"]
    dataset_ids: list[Ident] = Field(default_factory=list, max_length=4)
    claim_ids: list[Ident] = Field(min_length=1, max_length=5)


class KeyTopicsProposal(ClosedModel):
    topics: list[KeyTopic] = Field(min_length=1, max_length=10)


class AnimatedScene(ProposedScene):
    sketch: MotionSketch
    direction: None = None


class ScenesProposal(ClosedModel):
    scenes: list[AnimatedScene] = Field(min_length=1, max_length=40)
    notes: list[ShortText] = Field(default_factory=list, max_length=16)
    coverage: list[CoverageClaim] = Field(default_factory=list, max_length=12)


class LabProposal(ClosedModel):
    lab: ProposedLab | None


class PageProposal(ClosedModel):
    page: ProposedPage
