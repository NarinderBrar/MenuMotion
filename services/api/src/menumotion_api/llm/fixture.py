"""Fixed synthetic responses, never an inference engine or a network adapter."""

import json
from typing import Literal

from pydantic import Field

from menumotion_api.llm.types import (
    ClosedModel,
    ProviderFailure,
    ProviderRequest,
    ProviderResponse,
    Usage,
)

Scenario = Literal[
    "success", "refusal", "retry", "fallback", "invalid_output", "tool_use", "unknown_usage"
]


class CheckOutput(ClosedModel):
    synthetic: Literal[True]
    message: str = Field(min_length=1, max_length=200)


class FixtureProvider:
    network = False

    def __init__(self, scenario: Scenario = "success"):
        self.scenario = scenario
        self.calls: list[ProviderRequest] = []

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls.append(request)
        usage = Usage(
            input_tokens=40,
            output_tokens=20,
            cache_read_input_tokens=10,
            cache_creation_input_tokens=5,
        )
        if self.scenario == "unknown_usage":
            raise ProviderFailure(sent=True, retryable=True)
        if self.scenario == "retry" and len(self.calls) == 1:
            raise ProviderFailure(sent=False, retryable=True)
        if self.scenario == "refusal" or (
            self.scenario == "fallback" and request.model != "fixture/fallback-v1"
        ):
            return ProviderResponse(stop_reason="refusal", usage=usage)
        if self.scenario == "tool_use":
            return ProviderResponse(stop_reason="tool_use", usage=usage, tool_calls=("forbidden",))
        body = {
            "synthetic": True,
            "message": (
                "Local structured-output check passed; no inference or external request was made."
            ),
        }
        return ProviderResponse(
            stop_reason="end_turn",
            usage=usage,
            output='{"unexpected":true}' if self.scenario == "invalid_output" else json.dumps(body),
        )
