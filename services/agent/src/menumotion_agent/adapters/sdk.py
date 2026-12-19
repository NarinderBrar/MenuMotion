"""Strict render contracts; paths in results are relative to the output directory."""

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, Self, runtime_checkable

from pydantic import Field, model_validator

from menumotion_specs.canonical import content_hash
from menumotion_specs.models import (
    AdapterName,
    ArtifactRef,
    Check,
    Contract,
    Estimate,
    EvidenceLabel,
    Hash,
    Issue,
    JobEnvelope,
    RenderSpec,
    Template,
)

__all__ = [
    "Adapter",
    "TemplateDef",
    "Chunk",
    "OutputFile",
    "RenderResult",
    "catalog_entries",
    "cache_key",
    "JobEnvelope",
]


class TemplateDef(Contract):
    name: Template
    params_schema: dict[str, Any]
    description: Annotated[str, Field(min_length=1, max_length=400)]
    representative_time: Annotated[float, Field(ge=0)]
    representative_frame: Annotated[str, Field(min_length=1, max_length=300)]
    allowed_labels: tuple[EvidenceLabel, ...] = Field(min_length=1)
    data: Literal["none", "dataset", "figure", "equation"] = "none"
    chart: bool = False


class Chunk(Contract):
    spec: RenderSpec
    start_frame: Annotated[int, Field(ge=0)]
    end_frame: Annotated[int, Field(ge=1)]  # exclusive

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if not self.start_frame < self.end_frame <= self.spec.timing.frames:
            raise ValueError("Chunk range must be inside the render timeline")
        return self


class OutputFile(ArtifactRef):
    path: Annotated[str, Field(min_length=1, max_length=200)]
    size_bytes: Annotated[int, Field(ge=1)]


class RenderResult(Contract):
    files: Annotated[list[OutputFile], Field(min_length=1, max_length=60)]
    tool_versions: dict[str, str]
    logs: Annotated[str, Field(max_length=16384)] = ""
    logs_digest: Hash
    checks: list[Check] = Field(default_factory=list)


@runtime_checkable
class Adapter(Protocol):
    name: AdapterName

    @property
    def version(self) -> str: ...

    def catalog(self) -> list[TemplateDef]: ...
    def validate(self, spec: RenderSpec) -> list[Issue]: ...
    def estimate(self, spec: RenderSpec) -> Estimate: ...
    def plan(self, spec: RenderSpec) -> list[Chunk]: ...
    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult: ...
    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]: ...


def catalog_entries(adapters: Iterable[Adapter]) -> list[dict[str, Any]]:
    entries = []
    for adapter in adapters:
        for template in adapter.catalog():
            entry = template.model_dump(exclude={"representative_time"})
            entry.update(
                adapter=adapter.name,
                surface="video",
                status="implemented",
                representative_frame=(
                    f"{template.representative_time:g}s: {template.representative_frame}"
                ),
            )
            entries.append(entry)
    if len({entry["name"] for entry in entries}) != len(entries):
        raise ValueError("Duplicate template names")
    return sorted(entries, key=lambda entry: entry["name"])


def cache_key(spec: RenderSpec, chunk: Chunk, adapter_version: str) -> str:
    if chunk.spec != spec:
        raise ValueError("Chunk and render spec differ")
    return content_hash(
        {
            "spec": spec.model_dump(mode="json"),
            "start_frame": chunk.start_frame,
            "end_frame": chunk.end_frame,
            "adapter_version": adapter_version,
        }
    )
