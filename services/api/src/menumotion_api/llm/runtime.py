"""Host-owned provider registration and per-stage routing configuration."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from menumotion_api.llm.agy_provider import AgyProvider, validate_model_effort
from menumotion_api.llm.claude_code_provider import ClaudeCodeProvider
from menumotion_api.llm.codex_provider import CodexProvider
from menumotion_api.llm.command_provider import CommandProvider
from menumotion_api.llm.fixture import FixtureProvider
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.openai_provider import RATES, OpenAIProvider
from menumotion_api.llm.opencode_provider import OpencodeProvider
from menumotion_api.llm.types import (
    ClosedModel,
    GatewayConfig,
    Name,
    Provider,
    Rates,
    Route,
    Stage,
    StageConfig,
    content_hash,
)
from menumotion_api.projects import ProjectStore


class ProviderConfig(ClosedModel):
    adapter: Literal["fixture", "openai", "claude-code", "opencode", "agy", "codex", "command"]
    command: tuple[str, ...] = ()
    network: bool = Field(default=True, strict=True)

    @model_validator(mode="after")
    def command_only_for_wrapper(self) -> "ProviderConfig":
        if self.adapter == "command":
            if not self.command or any(not arg or "\0" in arg for arg in self.command):
                raise ValueError("Command adapters require a nonempty argument list")
        elif self.command:
            raise ValueError("Only command adapters accept command arguments")
        elif self.adapter != "fixture" and not self.network:
            raise ValueError("Built-in external adapters require network=true")
        return self

    def build(self) -> Provider:
        if self.adapter == "command":
            return CommandProvider(self.command, network=self.network)
        factories: dict[str, Callable[[], Provider]] = {
            "fixture": FixtureProvider,
            "openai": OpenAIProvider,
            "claude-code": ClaudeCodeProvider,
            "opencode": OpencodeProvider,
            "agy": AgyProvider,
            "codex": CodexProvider,
        }
        return factories[self.adapter]()


class RuntimeConfig(ClosedModel):
    providers: dict[Name, ProviderConfig] = Field(min_length=1)
    gateway: GatewayConfig

    @model_validator(mode="after")
    def validate_routes(self) -> "RuntimeConfig":
        if not self.gateway.routes:
            raise ValueError("Configure at least one stage route")
        for stage in self.gateway.routes.values():
            for route in (stage.primary, *stage.fallbacks):
                provider = self.providers.get(route.provider)
                if provider is None:
                    raise ValueError(f"Unregistered provider: {route.provider}")
                network = provider.adapter != "fixture" and provider.network
                if network and not self.gateway.allow_network:
                    raise ValueError("External routes require allow_network=true")
                if provider.adapter == "agy":
                    validate_model_effort(route.model, route.effort)
                if provider.adapter == "openai":
                    if route.model not in RATES or route.rates != RATES[route.model]:
                        raise ValueError("OpenAI routes require a supported model and its rates")
        return self

    @classmethod
    def load(cls, path: Path) -> "RuntimeConfig":
        raw = path.read_bytes()
        if isinstance(json.loads(raw), dict) and "use" in json.loads(raw):
            return RoutingFile.model_validate_json(raw).runtime()
        return cls.model_validate_json(raw)

    def build_gateway(
        self, store: ProjectStore, *, required_stages: tuple[Stage, ...] = ()
    ) -> Gateway:
        missing = set(required_stages) - self.gateway.routes.keys()
        if missing:
            raise ValueError("Missing stage routes: " + ", ".join(sorted(missing)))
        # Adapter/command changes must invalidate cached results too. Commands
        # should point to versioned wrappers; file contents are not fingerprinted.
        identity = {**self.model_dump(mode="json"), "gateway": self.gateway.identity()}
        version = "runtime-" + content_hash(identity)[7:]
        config = self.gateway.model_copy(update={"version": version})
        return Gateway(store, {name: spec.build() for name, spec in self.providers.items()}, config)


class Preset(ClosedModel):
    """One provider/model choice; agent CLIs bill nothing through the gateway."""

    provider: Literal["claude-code", "opencode", "agy", "codex"]
    model: Name
    effort: Literal["low", "medium", "high"] = "medium"
    rates: Rates = Field(
        default_factory=lambda: Rates(input=0, output=0, cache_read=0, cache_creation=0)
    )


class RoutingFile(ClosedModel):
    """Compact host routing: the ``use`` line picks the provider and model for every stage.

    Stages list only their limits (timeouts, token bounds, attempts); the preset named
    by ``use`` becomes every stage's primary route. Switching providers is a one-line
    change (see infra/llm/routing.json).
    """

    use: Name
    presets: dict[Name, Preset] = Field(min_length=1)
    stages: dict[Stage, StageConfig] = Field(min_length=1)
    allow_network: bool = Field(default=True, strict=True)
    # Detailed video calls may read local skills and use the web (see llm/skills.py).
    detailed_skills: bool = Field(default=False, strict=True)
    # Build shared 3D assets once for Detailed Blender scenes (plan Phase 7).
    reusable_assets: bool = Field(default=True, strict=True)

    @model_validator(mode="after")
    def preset_chooses_routes(self) -> "RoutingFile":
        if self.use not in self.presets:
            raise ValueError(f"Unknown preset in use: {self.use}")
        if any({"primary", "fallbacks"} & stage.model_fields_set for stage in self.stages.values()):
            raise ValueError("Stages list limits only; the preset in use chooses the route")
        return self

    def runtime(self) -> RuntimeConfig:
        preset = self.presets[self.use]
        route = Route(
            provider=preset.provider, model=preset.model, effort=preset.effort, rates=preset.rates
        )
        return RuntimeConfig(
            providers={preset.provider: ProviderConfig(adapter=preset.provider)},
            gateway=GatewayConfig(
                version=f"routing-{self.use}",
                allow_network=self.allow_network,
                detailed_skills=self.detailed_skills,
                reusable_assets=self.reusable_assets,
                routes={
                    stage: limits.model_copy(update={"primary": route})
                    for stage, limits in self.stages.items()
                },
            ),
        )
