"""Synthetic solid-colour PNGs, without imaging dependencies or evidence claims."""

import hashlib
import platform
import struct
import zlib
from collections.abc import Callable
from pathlib import Path

from menumotion_agent.adapters.sdk import Chunk, OutputFile, RenderResult, TemplateDef
from menumotion_specs.models import AdapterName, Check, Estimate, Issue, RenderSpec


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


class ReferenceAdapter:
    name: AdapterName = "compositor"

    @property
    def version(self) -> str:
        # Source fingerprint detects stale sandbox images. Runtime library versions
        # differ between the host (which computes cache keys) and the sandbox image,
        # so they are recorded per render in ``tool_versions`` instead.
        sources = b"".join(
            Path(__file__).with_name(name).read_bytes()
            for name in ("reference.py", "sdk.py", "harness.py")
        )
        return "reference-1+" + hashlib.sha256(sources).hexdigest()

    def catalog(self) -> list[TemplateDef]:
        return [
            TemplateDef(
                name="reference_card@1",
                description="Synthetic solid-colour reference frames",
                params_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "colour": {"type": "integer", "minimum": 0, "maximum": 16777215}
                    },
                },
                representative_time=0.0,
                representative_frame="Solid colour with frame-index channel",
                allowed_labels=("illustration",),
            )
        ]

    def validate(self, spec: RenderSpec) -> list[Issue]:
        colour = spec.params.get("colour", 0x336699)
        valid = (
            spec.adapter == self.name
            and spec.adapter_version == self.version
            and spec.template == "reference_card@1"
            and set(spec.params) <= {"colour"}
            and type(colour) is int
            and 0 <= colour <= 0xFFFFFF
            and max(spec.resolution) <= 512
            and spec.timing.frames <= 60
            and not spec.inputs
            and spec.results_ref is None
        )
        return (
            []
            if valid
            else [
                Issue(
                    code="reference_spec",
                    severity="error",
                    message="Reference adapter requires bounded synthetic inputs",
                )
            ]
        )

    def estimate(self, spec: RenderSpec) -> Estimate:
        return Estimate(
            seconds=float(spec.timing.frames), frames=spec.timing.frames, pool="cpu", cost_usd=0.0
        )

    def plan(self, spec: RenderSpec) -> list[Chunk]:
        if self.validate(spec):
            raise ValueError("Invalid reference specification")
        return [Chunk(spec=spec, start_frame=0, end_frame=spec.timing.frames)]

    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult:
        if self.validate(chunk.spec):
            raise ValueError("Invalid reference specification")
        width, height = chunk.spec.resolution
        colour = int(str(chunk.spec.params.get("colour", 0x336699)))
        files = []
        for frame in range(chunk.start_frame, chunk.end_frame):
            pixel = bytes((colour >> 16, (colour >> 8) & 255, (colour + frame) & 255))
            if chunk.spec.alpha:
                pixel += b"\xff"
            raw = (b"\0" + pixel * width) * height

            def block(kind: bytes, data: bytes) -> bytes:
                return (
                    struct.pack("!I", len(data))
                    + kind
                    + data
                    + struct.pack("!I", zlib.crc32(kind + data))
                )

            png = (
                b"\x89PNG\r\n\x1a\n"
                + block(
                    b"IHDR",
                    struct.pack(
                        "!IIBBBBB", width, height, 8, 6 if chunk.spec.alpha else 2, 0, 0, 0
                    ),
                )
                + block(b"IDAT", zlib.compress(raw))
                + block(b"IEND", b"")
            )
            name = f"frame-{frame:06}.png"
            (out / name).write_bytes(png)
            files.append(
                OutputFile(
                    name=f"frame-{frame}", path=name, sha256=digest(png), size_bytes=len(png)
                )
            )
            on_progress((frame - chunk.start_frame + 1) / (chunk.end_frame - chunk.start_frame))
        return RenderResult(
            files=files,
            tool_versions={
                "adapter": self.version,
                "python": platform.python_version(),
                "zlib": zlib.ZLIB_RUNTIME_VERSION,
            },
            logs_digest=digest(b""),
        )

    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
        return [
            Check(
                code="reference_outputs",
                passed=(bool(result.files) and result.tool_versions.get("adapter") == self.version),
                message="Reference output identity and adapter version checked",
            )
        ]
