"""Reviewed procedural Blender kits. Catalog/validation never import bpy."""

import hashlib
import json
import struct
import subprocess
from collections.abc import Callable
from pathlib import Path

from menumotion_agent.adapters.manim_adapter import schema_accepts
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk, OutputFile, RenderResult, TemplateDef
from menumotion_specs.models import AdapterName, Check, Estimate, Issue, RenderSpec

BLENDER_VERSION = "4.5.16"
CHUNK_FRAMES = 4


def realistic(spec: RenderSpec) -> bool:
    """Cycles only when the scene asks for it; otherwise fast Workbench shading."""
    return spec.params.get("render_style") == "realistic"


def chunk_limit(spec: RenderSpec) -> int:
    # A final Cycles frame takes over a minute on CPU, so it gets its own job.
    return 1 if spec.quality == "final" and realistic(spec) else CHUNK_FRAMES


class BlenderAdapter:
    name: AdapterName = "blender"

    def __init__(self) -> None:
        self._output: Path | None = None
        self._range: tuple[int, int] | None = None

    @property
    def version(self) -> str:
        paths = [
            Path(__file__).with_name(name)
            for name in (
                "blender_adapter.py",
                "blender_scene.py",
                "manim_adapter.py",
                "sdk.py",
                "harness.py",
                "reference.py",
            )
        ]
        return (
            "blender-"
            + BLENDER_VERSION
            + "+"
            + hashlib.sha256(b"".join(p.read_bytes() for p in paths)).hexdigest()
        )

    def catalog(self) -> list[TemplateDef]:
        return [
            TemplateDef(
                name="hero_object_closeup@1",
                description=(
                    "Volumetric scientific object with layered geometry, studio lights, "
                    "camera motion and cargo/bubble actions."
                ),
                representative_time=0.5,
                representative_frame="Layered tube or Janus sphere with illuminated cargo.",
                allowed_labels=("illustration",),
                params_schema={
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["object"],
                    "properties": {
                        "object": {"enum": ["tube_motor", "janus_sphere"]},
                        "camera": {"enum": ["static", "dolly_in", "orbit"]},
                        "view": {"enum": ["exterior", "cutaway"]},
                        "action": {
                            "enum": [
                                "propulsion",
                                "cargo_transport",
                                "pickup_release",
                                "field_steering",
                                "orbit",
                            ]
                        },
                        "bubbles": {"type": "number", "minimum": 0, "maximum": 1},
                        "cargo_count": {"type": "integer", "minimum": 0, "maximum": 24},
                        "render_style": {"enum": ["shaded", "realistic"]},
                    },
                },
            )
        ]

    def validate(self, spec: RenderSpec) -> list[Issue]:
        valid = (
            spec.adapter == self.name
            and spec.adapter_version == self.version
            and spec.template == "hero_object_closeup@1"
            and not spec.inputs
            and spec.results_ref is None
            and not spec.alpha
            and spec.resolution in ([960, 540], [640, 360], [1920, 1080])
            and spec.timing.fps in (15, 30)
            and 1 <= spec.timing.frames <= 5400
            and (spec.quality != "still" or spec.timing.frames == 1)
            and schema_accepts(spec.params, self.catalog()[0].params_schema)
        )
        return (
            []
            if valid
            else [
                Issue(
                    code="blender_spec",
                    severity="error",
                    message="Unsupported Blender kit, parameters, runtime or render dimensions",
                )
            ]
        )

    def estimate(self, spec: RenderSpec) -> Estimate:
        if self.validate(spec):
            raise ValueError("Invalid Blender specification")
        return Estimate(
            pool="cpu",
            frames=spec.timing.frames,
            seconds=spec.timing.frames
            * ((70 if spec.quality == "final" else 5) if realistic(spec) else 2),
            cost_usd=0,
        )

    def plan(self, spec: RenderSpec) -> list[Chunk]:
        if self.validate(spec):
            raise ValueError("Invalid Blender specification")
        limit = chunk_limit(spec)
        return [
            Chunk(spec=spec, start_frame=i, end_frame=min(i + limit, spec.timing.frames))
            for i in range(0, spec.timing.frames, limit)
        ]

    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult:
        limit = chunk_limit(chunk.spec)
        if self.validate(chunk.spec) or chunk.end_frame - chunk.start_frame > limit:
            raise ValueError("Invalid Blender chunk")
        if {p.name for p in inputs.iterdir()} != {"request.json"}:
            raise ValueError("Blender kit accepts no external executable assets")
        out.mkdir(exist_ok=True, parents=True)
        # Only this reviewed script executes; no request field can choose Python code.
        script = Path(__file__).with_name("blender_scene.py")
        report = out / "blender.json"
        completed = subprocess.run(
            (
                "blender",
                "--background",
                "--factory-startup",
                "--threads",
                "2",
                "--python",
                str(script),
                "--",
                str(inputs / "request.json"),
                str(out),
            ),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=170,
            check=False,
        )
        if completed.returncode != 0 or not report.is_file():
            raise ValueError("Blender did not complete the reviewed scene")
        metadata = json.loads(report.read_text())
        report.unlink()
        files = []
        for frame in range(chunk.start_frame, chunk.end_frame):
            name = f"frame-{frame:06}.png"
            raw = (out / name).read_bytes()
            files.append(
                OutputFile(
                    name=f"frame-{frame}", path=name, sha256=digest(raw), size_bytes=len(raw)
                )
            )
            on_progress((frame - chunk.start_frame + 1) / (chunk.end_frame - chunk.start_frame))
        self._output, self._range = out, (chunk.start_frame, chunk.end_frame)
        return RenderResult(
            files=files,
            tool_versions={"adapter": self.version, **metadata},
            logs_digest=digest(b""),
        )

    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
        good = result.tool_versions.get("adapter") == self.version and result.tool_versions.get(
            "blender"
        ) in {BLENDER_VERSION, BLENDER_VERSION + " LTS"}
        if self._output is not None and self._range is not None:
            good = good and len(result.files) == self._range[1] - self._range[0]
            for item in result.files:
                raw = (self._output / item.path).read_bytes()
                good = (
                    good
                    and len(raw) > 33
                    and raw[:8] == b"\x89PNG\r\n\x1a\n"
                    and list(struct.unpack("!II", raw[16:24])) == spec.resolution
                )
        return [
            Check(
                code="blender_output",
                passed=bool(good),
                message="Blender version, render dimensions and frame count match the approved kit",
            )
        ]
