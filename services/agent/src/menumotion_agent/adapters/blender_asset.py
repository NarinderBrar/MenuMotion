"""Reusable asset builder (plan Phase 7). Host methods validate; execution is sandboxed.

One request builds one asset from checked `build_asset(bpy)` code or from supplied
coordinates, exports a GLB and returns a deterministic geometry report and four
inspection views of that exported file.
"""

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
from menumotion_agent.adapters.blender_code_policy import check_asset_code
from menumotion_agent.adapters.harness import RenderFailure
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk, OutputFile, RenderResult, TemplateDef
from menumotion_specs.models import (
    AdapterName,
    AssetBuildSpec,
    Check,
    Estimate,
    GeometryReport,
    Issue,
    RenderSpec,
)

TEMPLATE = "asset_build@1"
VIEW_RESOLUTION = [480, 270]
VIEWS = 4
MAX_GLB_BYTES = 24 * 1024 * 1024


class BlenderAssetAdapter:
    name: AdapterName = "blender_asset"

    @property
    def version(self) -> str:
        sources = b"".join(
            Path(__file__).with_name(name).read_bytes()
            for name in (
                "blender_asset.py",
                "asset_blender_build.py",
                "blender_code_policy.py",
                "code_policy.py",
                "sdk.py",
                "harness.py",
            )
        )
        schema = json.dumps(AssetBuildSpec.model_json_schema(), sort_keys=True).encode()
        return f"blender-asset-{BLENDER_VERSION}+{hashlib.sha256(sources + schema).hexdigest()}"

    def catalog(self) -> list[TemplateDef]:
        return [
            TemplateDef(
                name=TEMPLATE,
                params_schema=AssetBuildSpec.model_json_schema(),
                description="Build, export and inspect one reusable 3D asset.",
                allowed_labels=("illustration",),
                representative_time=0,
                representative_frame="Inspection view of the exported asset.",
            )
        ]

    def validate(self, spec: RenderSpec) -> list[Issue]:
        errors: list[str] = []
        if (
            spec.adapter != self.name
            or spec.adapter_version != self.version
            or spec.template != TEMPLATE
        ):
            errors.append("Asset adapter, version and template must match")
        if spec.inputs or spec.alpha or spec.results_ref is not None:
            errors.append("Asset builds cannot read files or request transparency")
        if spec.quality != "still" or spec.resolution != VIEW_RESOLUTION or spec.timing.frames != 1:
            errors.append("Asset builds use one fixed inspection request")
        try:
            build = AssetBuildSpec.model_validate(spec.params)
            if build.code is not None:
                if hashlib.sha256(build.code.encode()).hexdigest() != (build.code_hash or "")[7:]:
                    errors.append("Builder code hash differs from its source")
                errors.extend(check_asset_code(build.code))
        except ValidationError:
            errors.append("Asset build contract is invalid")
        return [Issue(code="asset_build", severity="error", message=m) for m in errors]

    def estimate(self, spec: RenderSpec) -> Estimate:
        return Estimate(seconds=20, frames=VIEWS, pool="cpu", cost_usd=0)

    def plan(self, spec: RenderSpec) -> list[Chunk]:
        if self.validate(spec):
            raise ValueError("Asset build failed validation")
        return [Chunk(spec=spec, start_frame=0, end_frame=1)]

    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult:
        if os.environ.get("MENUMOTION_RENDER_SANDBOX") != "1":
            raise RenderFailure(
                "generated_code_execution", "Asset builders run only in the offline sandbox"
            )
        if self.validate(chunk.spec):
            raise RenderFailure("render_spec", "Asset build failed validation")
        build = AssetBuildSpec.model_validate(chunk.spec.params)
        out.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(prefix="blender-asset-", dir="/tmp") as scratch:
            source = Path(scratch) / "asset.py"
            source.write_text(build.code or "")
            result = subprocess.run(
                (
                    "blender",
                    "--background",
                    "--factory-startup",
                    "--threads",
                    "2",
                    "--python",
                    str(Path(__file__).with_name("asset_blender_build.py")),
                    "--",
                    str(inputs / "request.json"),
                    str(out),
                    str(source),
                ),
                capture_output=True,
                text=True,
                timeout=160,
                check=False,
            )
        metadata_path = out / "blender.json"
        if result.returncode or not metadata_path.is_file():
            raise RenderFailure(
                "generated_code_execution", "Asset build failed: " + result.stderr[-1800:]
            )
        metadata = json.loads(metadata_path.read_text())
        metadata_path.unlink()
        glb = (out / "asset.glb").read_bytes()
        if not 12 < len(glb) <= MAX_GLB_BYTES or glb[:4] != b"glTF":
            raise RenderFailure("output_integrity", "Asset export is not a bounded GLB")
        raw_report = (out / "report.json").read_bytes()
        report = GeometryReport.model_validate_json(raw_report)
        if report.asset_sha256 != digest(glb):
            raise RenderFailure("output_integrity", "Geometry report describes another file")
        files = [
            OutputFile(name="asset", path="asset.glb", sha256=digest(glb), size_bytes=len(glb)),
            OutputFile(
                name="report",
                path="report.json",
                sha256=digest(raw_report),
                size_bytes=len(raw_report),
            ),
        ]
        for index in range(VIEWS):
            raw = (out / f"view-{index}.png").read_bytes()
            if (
                len(raw) <= 33
                or raw[:8] != b"\x89PNG\r\n\x1a\n"
                or list(struct.unpack("!II", raw[16:24])) != VIEW_RESOLUTION
            ):
                raise RenderFailure("output_integrity", "Inspection view dimensions differ")
            files.append(
                OutputFile(
                    name=f"view-{index}",
                    path=f"view-{index}.png",
                    sha256=digest(raw),
                    size_bytes=len(raw),
                )
            )
        on_progress(1.0)
        return RenderResult(
            files=files,
            logs_digest=digest(b""),
            tool_versions={
                "adapter": self.version,
                "blender": BLENDER_VERSION,
                "python": str(metadata.get("python", "")),
                "asset_id": build.asset.id,
                "asset_sha256": report.asset_sha256,
                "code_hash": build.code_hash or "coordinates",
            },
        )

    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
        build = AssetBuildSpec.model_validate(spec.params)
        names = [item.path for item in result.files]
        valid = (
            not self.validate(spec)
            and result.tool_versions.get("adapter") == self.version
            and result.tool_versions.get("asset_id") == build.asset.id
            and names == ["asset.glb", "report.json", *[f"view-{i}.png" for i in range(VIEWS)]]
        )
        return [
            Check(
                code="asset_build_integrity",
                passed=valid,
                message="Asset export, report and inspection views match the request",
            )
        ]
