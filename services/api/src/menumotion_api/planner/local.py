"""Explicit host-only combined planning through an already-installed loopback model.

Zero virtual rates, no external provider, no model download. The gateway still
reserves, records and validates the call; the model's JSON is constrained by the
``PlanProposal`` schema and then re-validated by deterministic planner rules.
"""

from typing import Any
from uuid import UUID

from menumotion_agent.local_model import LocalModel

from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import (
    GatewayConfig,
    ProviderRequest,
    ProviderResponse,
    Rates,
    Route,
    Stage,
    StageConfig,
    Usage,
)
from menumotion_api.planner.service import plan_project
from menumotion_api.projects import ProjectStore

LOCAL_PROMPT_BYTES = 40000  # menumotion_agent.local_model hard bound
MARKER = "\n<<<UNTRUSTED_CONTEXT_JSON>>>\n"
PLAN_STAGES = frozenset({Stage.KEY_CLAIMS, Stage.PLAN, Stage.LAB, Stage.PAGE})
OUTPUT_TOKENS = {Stage.KEY_CLAIMS: 1500, Stage.PLAN: 3000, Stage.LAB: 2500, Stage.PAGE: 1500}


GRAMMAR_UNSUPPORTED = frozenset({"minLength", "maxLength"})


def grammar_schema(value: Any) -> Any:
    """Schema for constrained decoding. llama.cpp cannot build a grammar for long string
    length bounds; they are dropped here only. The gateway still validates every
    response against the full Pydantic schema, so no bound is relaxed."""
    if isinstance(value, dict):
        return {
            key: grammar_schema(item)
            for key, item in value.items()
            if key not in GRAMMAR_UNSUPPORTED
        }
    if isinstance(value, list):
        return [grammar_schema(item) for item in value]
    return value


class PlanLoopbackProvider:
    network = False  # only the fixed loopback endpoint validated by LocalModel

    def __init__(self, model: LocalModel):
        self.model = model

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.model != self.model.name or request.stage not in PLAN_STAGES:
            raise ValueError("Unexpected local model route")
        system, _, rest = request.prompt.partition("\nUse only the output schema.")
        context = MARKER.lstrip("\n") + rest.split(MARKER, 1)[1]
        reply = self.model.chat(
            system,
            context,
            grammar_schema(request.output_schema),
            max_output_tokens=min(request.max_output_tokens, 4096),
            timeout=min(request.timeout_seconds, 120),
        )
        total, cached = reply["prompt_eval_count"], reply.get("prompt_eval_cached_count", 0)
        if type(cached) is not int or not 0 <= cached <= total:
            raise ValueError("Invalid local cached usage")
        return ProviderResponse(
            stop_reason="stop",
            output=reply["message"]["content"],
            usage=Usage(
                input_tokens=total - cached,
                cache_read_input_tokens=cached,
                output_tokens=reply["eval_count"],
            ),
        )


def local_gateway(store: ProjectStore, model: LocalModel) -> Gateway:
    return Gateway(
        store,
        {"ollama_loopback": PlanLoopbackProvider(model)},
        GatewayConfig(
            version="installed-loopback-plan-v2",
            routes={
                stage: StageConfig(
                    primary=Route(
                        provider="ollama_loopback",
                        model=model.name,
                        effort="high",
                        rates=Rates(input=0, output=0, cache_read=0, cache_creation=0),
                    ),
                    max_attempts=1,
                    timeout_seconds=120,
                    max_input_tokens=LOCAL_PROMPT_BYTES + 4096,
                    max_output_tokens=output_tokens,
                    request_cap_microusd=0,
                )
                # ~30 tokens/s measured on the local GPU: each part must finish in 120 s.
                for stage, output_tokens in (
                    (Stage.PLAN, 3000),
                    (Stage.LAB, 2500),
                    (Stage.PAGE, 1500),
                )
            },
        ),
    )


def create_local_plan(
    project_id: UUID,
    owner_id: UUID,
    pack_id: UUID,
    store: ProjectStore,
    model_name: str,
    key: str,
) -> dict[str, Any]:
    model = LocalModel.installed(model_name)
    return plan_project(
        project_id,
        owner_id,
        pack_id,
        store,
        local_gateway(store, model),
        key,
        context_bytes=LOCAL_PROMPT_BYTES,
    )
