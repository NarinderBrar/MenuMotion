"""Generated Blender adapter. Host methods inspect data; execution requires the offline sandbox."""

import hashlib
import json
import os
import struct
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from menumotion_agent.adapters.blender_adapter import BLENDER_VERSION
from menumotion_agent.adapters.blender_code_policy import check_blender_code
from menumotion_agent.adapters.harness import RenderFailure
from menumotion_agent.adapters.layout import chunk_frames, tier_settings
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk, OutputFile, RenderResult, TemplateDef
from menumotion_specs.models import AdapterName, Check, CodeScene, Estimate, Issue, RenderSpec

MAX_ASSET_BYTES = 24 * 1024 * 1024


# Cycles path tracing costs seconds per frame on two CPU threads, so realistic chunks
# stay short enough to finish inside the sandbox time limit; Workbench keeps full chunks.
REALISTIC_PREVIEW_FRAMES = 8


def frame_limit(spec: RenderSpec, scene: CodeScene) -> int:
    if scene.render_style != "realistic":
        return chunk_frames(spec.resolution)
    if spec.quality == "final":
        return 1
    return min(REALISTIC_PREVIEW_FRAMES, chunk_frames(spec.resolution))


class BlenderCodeAdapter:
    name: AdapterName = "blender_code"

    @property
    def version(self) -> str:
        sources = b"".join(
            Path(__file__).with_name(name).read_bytes()
            for name in (
                "blender_code.py",
                "blender_code_policy.py",
                "code_policy.py",
                "blender_adapter.py",
                "blender_scene.py",
                "generated_blender_scene.py",
                "sdk.py",
                "harness.py",
                "layout.py",
            )
        )
        schema = json.dumps(CodeScene.model_json_schema(), sort_keys=True).encode()
        digest = hashlib.sha256(sources + schema).hexdigest()
        return f"blender-code-{BLENDER_VERSION}+{digest}"

    def catalog(self) -> list[TemplateDef]:
        return [
            TemplateDef(
                name="generated_blender@1",
                params_schema=CodeScene.model_json_schema(),
                description="Generated 3D illustration from locked facts and a paper style guide.",
                allowed_labels=("illustration",),
                representative_time=0.5,
                representative_frame="Representative frame from generated Blender illustration.",
            )
        ]

    def validate(self, spec: RenderSpec) -> list[Issue]:
        errors: list[str] = []
        if (
            spec.adapter != self.name
            or spec.adapter_version != self.version
            or spec.template != "generated_blender@1"
        ):
            errors.append("Generated Blender adapter, version and template must match")
        if spec.alpha or spec.results_ref is not None:
            errors.append("Generated Blender scenes cannot read files or request transparency")
        tier = tier_settings(spec.quality)
        if list(tier.resolution) != spec.resolution or tier.fps != spec.timing.fps:
            errors.append("Use a supported rendering tier")
        try:
            scene = CodeScene.model_validate(spec.params)
            if scene.adapter != self.name:
                errors.append("Generated payload renderer must match the visual adapter")
            # The only files a generated scene may receive are its declared assets,
            # staged by the harness; the scene code itself never opens a file.
            if spec.inputs != [instance.glb for instance in scene.assets] or len(
                {ref.name for ref in spec.inputs}
            ) != len(spec.inputs):
                errors.append("Generated Blender inputs must be exactly the declared assets")
            if any(ref.visibility != "private" for ref in spec.inputs):
                errors.append("Asset inputs must be private artifacts")
            errors.extend(check_blender_code(scene))
        except ValidationError:
            errors.append("Generated Blender scene contract is invalid")
        return [
            Issue(code="generated_blender_code", severity="error", message=message)
            for message in errors
        ]

    def estimate(self, spec: RenderSpec) -> Estimate:
        return Estimate(
            seconds=spec.timing.frames / spec.timing.fps,
            frames=spec.timing.frames,
            pool="cpu",
            cost_usd=0,
        )

    def plan(self, spec: RenderSpec) -> list[Chunk]:
        if self.validate(spec):
            raise ValueError("Generated Blender scene failed validation")
        scene = CodeScene.model_validate(spec.params)
        limit = frame_limit(spec, scene)
        return [
            Chunk(spec=spec, start_frame=i, end_frame=min(i + limit, spec.timing.frames))
            for i in range(0, spec.timing.frames, limit)
        ]

    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult:
        if os.environ.get("MENUMOTION_RENDER_SANDBOX") != "1":
            raise RenderFailure(
                "generated_code_execution", "Generated code runs only in the offline render sandbox"
            )
        if self.validate(chunk.spec):
            raise RenderFailure("render_spec", "Generated Blender scene failed validation")
        scene = CodeScene.model_validate(chunk.spec.params)
        limit = frame_limit(chunk.spec, scene)
        if chunk.end_frame - chunk.start_frame > limit:
            raise RenderFailure("render_spec", "Generated Blender chunk exceeds frame limit")
        out.mkdir(exist_ok=True, parents=True)
        expected = {ref.name: ref.sha256 for ref in chunk.spec.inputs}
        if {p.name for p in inputs.iterdir()} - {"request.json"} != set(expected):
            raise RenderFailure("render_spec", "Undeclared or missing asset files")
        for name, sha in expected.items():
            path = inputs / name
            if (
                path.is_symlink()
                or not path.is_file()
                or not 12 < path.stat().st_size <= MAX_ASSET_BYTES
                or digest(path.read_bytes()) != sha
            ):
                raise RenderFailure("render_spec", "Asset file differs from its declared digest")
        with tempfile.TemporaryDirectory(prefix="blender-code-", dir="/tmp") as scratch:
            root = Path(scratch)
            source = root / "scene.py"
            source.write_text(scene.code)
            script = Path(__file__).with_name("generated_blender_scene.py")
            report = out / "blender.json"
            result = subprocess.run(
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
                    str(source),
                ),
                capture_output=True,
                text=True,
                timeout=140,
                check=False,
            )
            if result.returncode or not report.is_file():
                raise RenderFailure(
                    "generated_code_execution",
                    "Generated Blender scene failed: " + result.stderr[-1800:],
                )
            metadata = json.loads(report.read_text())
            report.unlink()
        files = []
        for frame in range(chunk.start_frame, chunk.end_frame):
            raw = (out / f"frame-{frame:06}.png").read_bytes()
            if (
                len(raw) <= 33
                or raw[:8] != b"\x89PNG\r\n\x1a\n"
                or list(struct.unpack("!II", raw[16:24])) != chunk.spec.resolution
            ):
                raise RenderFailure("output_integrity", "Generated frame dimensions differ")
            files.append(
                OutputFile(
                    name=f"frame-{frame}",
                    path=f"frame-{frame:06}.png",
                    sha256=digest(raw),
                    size_bytes=len(raw),
                )
            )
            on_progress((frame - chunk.start_frame + 1) / (chunk.end_frame - chunk.start_frame))
        return RenderResult(
            files=files,
            logs_digest=digest(b""),
            tool_versions={
                "adapter": self.version,
                "blender": BLENDER_VERSION,
                "python": metadata.get("python", ""),
                "code_hash": scene.code_hash,
                "render_style": scene.render_style,
                "backend": metadata.get("backend", ""),
                "samples": metadata.get("samples", ""),
                "representation": "illustrative",
            },
        )

    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
        scene = CodeScene.model_validate(spec.params)
        backend = "cycles-cpu" if scene.render_style == "realistic" else "workbench"
        limit = frame_limit(spec, scene)
        valid = (
            not self.validate(spec)
            and result.tool_versions.get("adapter") == self.version
            and result.tool_versions.get("code_hash") == scene.code_hash
            and result.tool_versions.get("render_style") == scene.render_style
            and result.tool_versions.get("backend") == backend
            and 0 < len(result.files) <= limit
        )
        return [
            Check(
                code="generated_blender_integrity",
                passed=valid,
                message="Generated Blender source, style and adapter identities match",
            )
        ]
