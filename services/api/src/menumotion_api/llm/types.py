"""Provider-neutral contracts, explicit routing and integer simulated pricing."""

import base64
import hashlib
import json
import struct
from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_BYTES = 256 * 1024


def canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def content_hash(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


class ClosedModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Stage(StrEnum):
    ROLES = "ambiguous_roles"
    DATA = "data_triage"
    EVIDENCE = "evidence_pack"
    KEY_CLAIMS = "key_claims"
    PLAN = "combined_plan"
    SCENE = "scene_parameters"
    LAB = "lab_spec"
    PAGE = "page_spec"
    REVISION = "scoped_revision"
    CLAIMS = "claim_checks"
    VISUAL = "visual_qa"
    FIGURE_ANALYSIS = "figure_analysis"
    # Draft video and lab instructions from the early paper reading (2026-11-16).
    INSTRUCTIONS = "draft_instructions"


# "locked": JSON only, no tools (every stage by default). "skills_web": the agent CLI may
# read the repo's local skills (copied into its scratch directory) and search or fetch the
# web; it never writes or edits files, runs MCP servers or delegates (see llm/skills.py).
# Only Detailed video calls ask for it, and the gateway grants it only when the routing
# file enables it.
Access = Literal["locked", "skills_web"]


Count = Annotated[int, Field(ge=0, le=1000000000, strict=True)]
Name = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,99}$")]


class Usage(ClosedModel):
    # Input tokens are mutually exclusive categories, normalized by each adapter.
    input_tokens: Count = 0
    output_tokens: Count = 0
    cache_read_input_tokens: Count = 0
    cache_creation_input_tokens: Count = 0

    @property
    def total_input(self) -> int:
        return self.input_tokens + self.cache_read_input_tokens + self.cache_creation_input_tokens


class Rates(ClosedModel):
    """Virtual micro-USD per million tokens; never provider price claims."""

    input: Count = 1000000
    output: Count = 2000000
    cache_read: Count = 100000
    cache_creation: Count = 1250000

    def cost(self, usage: Usage) -> int:
        numerator = (
            usage.input_tokens * self.input
            + usage.output_tokens * self.output
            + usage.cache_read_input_tokens * self.cache_read
            + usage.cache_creation_input_tokens * self.cache_creation
        )
        return (numerator + 999999) // 1000000


class Route(ClosedModel):
    provider: Name = "fixture"
    model: Name = "fixture/structured-v1"
    effort: Literal["low", "medium", "high"] = "medium"
    rates: Rates = Field(default_factory=Rates)


class StageConfig(ClosedModel):
    primary: Route = Field(default_factory=Route)
    fallbacks: tuple[Route, ...] = Field(default=(), max_length=2)
    fallback_on: tuple[Literal["refusal", "unavailable", "invalid_output", "max_tokens"], ...] = (
        "unavailable",
    )
    max_attempts: int = Field(default=2, ge=1, le=3, strict=True)
    max_input_tokens: int = Field(default=32768, ge=512, le=262144, strict=True)
    # Up to 32k for agent CLIs, whose reported output is summed over a whole session.
    max_output_tokens: int = Field(default=4096, ge=1, le=32768, strict=True)
    request_cap_microusd: Count = 100000
    # Total wall-clock deadline, including all attempts and schema corrections.
    timeout_seconds: int = Field(default=30, ge=1, le=600, strict=True)
    # Omitted for compatibility with routes that use one shared time budget.
    attempt_timeout_seconds: int | None = Field(default=None, ge=1, le=600, strict=True)

    def reservation(self, route: Route) -> int:
        return (
            self.max_input_tokens
            * max(route.rates.input, route.rates.cache_read, route.rates.cache_creation)
            + self.max_output_tokens * route.rates.output
            + 999999
        ) // 1000000

    @model_validator(mode="after")
    def bounded_fallbacks(self) -> "StageConfig":
        if len(self.fallbacks) >= self.max_attempts:
            raise ValueError("Fallback routes must fit within the total attempt bound")
        if (
            self.attempt_timeout_seconds is not None
            and self.attempt_timeout_seconds > self.timeout_seconds
        ):
            raise ValueError("Attempt timeout must not exceed the total stage timeout")
        return self


def local_routes() -> dict[Stage, StageConfig]:
    return {
        stage: StageConfig(
            primary=Route(
                model="fixture/" + stage.value,
                effort="high"
                if stage in {Stage.PLAN, Stage.LAB}
                else "low"
                if stage == Stage.ROLES
                else "medium",
            )
        )
        for stage in Stage
    }


class GatewayConfig(ClosedModel):
    version: Name = "local-fixture-v1"
    routes: dict[Stage, StageConfig] = Field(default_factory=local_routes)
    # External providers are refused unless an explicit host command opts in; the HTTP
    # self-check and API routes always use the default.
    allow_network: bool = Field(default=False, strict=True)
    detailed_visuals: bool = Field(default=False, strict=True)
    # Host routing opt-in for Detailed video calls to use local skills and the web.
    detailed_skills: bool = Field(default=False, strict=True)
    # Reusable 3D assets for Detailed Blender scenes (plan Phase 7). It decides whether
    # asset calls happen, not what any call returns, so it is never cache identity.
    reusable_assets: bool = Field(default=False, strict=True)

    def identity(self) -> dict[str, Any]:
        """The config as cache identity; the skills switch counts only once it is on, so
        turning it off reuses every result cached before the switch existed."""
        excluded = {"reusable_assets"} | (set() if self.detailed_skills else {"detailed_skills"})
        return self.model_dump(mode="json", exclude=excluded)


# Planner system prompts; the worst case (every template offered) keeps 300 spare.
PROMPT_SYSTEM_MAX = 36000


class Prompt(ClosedModel):
    version: Name
    # Planner prefixes are context-aware; the full catalog must still fit (see tests).
    system: str = Field(min_length=1, max_length=PROMPT_SYSTEM_MAX)


class ImageInput(ClosedModel):
    name: Name
    sha256: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    data_base64: str = Field(max_length=3_000_000)

    @model_validator(mode="after")
    def bounded_png(self) -> "ImageInput":
        raw = base64.b64decode(self.data_base64, validate=True)
        if not 33 <= len(raw) <= 2 * 1024 * 1024 or raw[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Image input must be a bounded PNG")
        width, height = struct.unpack("!II", raw[16:24])
        if width < 1 or height < 1 or width * height > 16_000_000:
            raise ValueError("Image dimensions exceed limit")
        if "sha256:" + hashlib.sha256(raw).hexdigest() != self.sha256:
            raise ValueError("Image identity differs")
        return self


class ProviderRequest(ClosedModel):
    stage: Stage
    model: Name
    effort: Literal["low", "medium", "high"]
    prompt: str = Field(max_length=MAX_BYTES)
    output_schema: dict[str, Any]
    max_input_tokens: int
    max_output_tokens: int
    timeout_seconds: int
    images: tuple[ImageInput, ...] = Field(default=(), max_length=8)
    tools: tuple[()] = ()
    tool_choice: Literal["none"] = "none"
    access: Access = "locked"
    # With "skills_web": the stage whose mapped skills are copied and whose turn cap and
    # web rule apply (llm/skills.py, token plan Step 7).
    skill_stage: Literal["brief", "director", "manim", "blender"] | None = None


class ProviderResponse(ClosedModel):
    stop_reason: Literal["end_turn", "stop", "refusal", "max_tokens", "tool_use"]
    output: str | None = Field(default=None, max_length=MAX_BYTES)
    usage: Usage | None = None
    tool_calls: tuple[str, ...] = ()


class Provider(Protocol):
    network: bool

    def generate(self, request: ProviderRequest) -> ProviderResponse: ...


class ProviderFailure(Exception):
    def __init__(self, *, sent: bool, retryable: bool = False, usage: Usage | None = None):
        self.sent, self.retryable, self.usage = sent, retryable, usage
        super().__init__("Provider request failed")


MESSAGES = {
    "cancelled": "Operation cancelled by the owner. No late output was accepted.",
    "refusal": (
        "The model declined this request. No output was accepted. "
        "Review the input or use an explicitly configured alternative."
    ),
    "invalid_output": (
        "The model response did not match the required schema. No output was accepted."
    ),
    "max_tokens": "The model reached the output limit. No partial output was accepted.",
    "tool_use": "The model attempted a tool call. Tool use is disabled and no output was accepted.",
    "unavailable": "The model service was unavailable. Try again later.",
    "unknown_usage": (
        "The response or usage could not be confirmed. "
        "The full reservation remains charged conservatively."
    ),
    "usage_limit": (
        "The provider reported usage outside the configured limits. No output was accepted."
    ),
    "revision_changed": "The project changed during the request. No stale output was accepted.",
    "deadline": "The request deadline expired. No late output was accepted.",
    "budget_cap": "This request would exceed the simulated request or project budget cap.",
}
