"""Fixed sandbox entry point, using the existing bounded ingest collection protocol."""

import json
import os
import time
from pathlib import Path

from menumotion_agent.adapters.blender_adapter import BlenderAdapter
from menumotion_agent.adapters.blender_asset import BlenderAssetAdapter
from menumotion_agent.adapters.blender_code import BlenderCodeAdapter
from menumotion_agent.adapters.harness import RenderFailure, execute_chunk
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.adapters.manim_code import ManimCodeAdapter
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter
from menumotion_agent.adapters.reference import ReferenceAdapter, digest
from menumotion_agent.adapters.sdk import Adapter, Chunk

SANDBOX_IMAGES = {
    "compositor": "menumotion-render:local",
    "manim": "menumotion-manim:local",
    "manim_code": "menumotion-manim:local",
    "matplotlib": "menumotion-matplotlib:local",
    "blender": "menumotion-blender:local",
    "blender_code": "menumotion-blender:local",
    "blender_asset": "menumotion-blender:local",
}
MANIM_MEMORY = "2g"
MANIM_TIMEOUT_SECONDS = 180
MANIM_JOB_TIMEOUT_SECONDS = 240


def get_adapter(name: str) -> Adapter:
    """Fixed reviewed allowlist; specs cannot select import paths."""
    if name == "compositor":
        return ReferenceAdapter()
    if name == "manim":
        return ManimAdapter()
    if name == "manim_code":
        return ManimCodeAdapter()
    if name == "matplotlib":
        return MatplotlibAdapter()
    if name == "blender":
        return BlenderAdapter()
    if name == "blender_code":
        return BlenderCodeAdapter()
    if name == "blender_asset":
        return BlenderAssetAdapter()
    raise ValueError("Unsupported sandbox adapter")


def main() -> None:
    os.environ["MENUMOTION_RENDER_SANDBOX"] = "1"
    # Host render mode (local only, host_runner.py) points these at a job folder.
    inputs = Path(os.environ.get("MENUMOTION_SANDBOX_INPUT", "/input"))
    output = Path(os.environ.get("MENUMOTION_SANDBOX_OUTPUT", "/output"))
    files = output / "files"
    files.mkdir()
    try:
        chunk = Chunk.model_validate_json((inputs / "request.json").read_bytes())
        result = execute_chunk(get_adapter(chunk.spec.adapter), chunk, inputs, files)
        for item in result.files:
            (files / item.path).rename(files / item.sha256[7:])
        report = result.model_dump_json().encode()
        sha = digest(report)
        (files / sha[7:]).write_bytes(report)
        manifest = [
            {"path": item.path, "sha256": item.sha256, "size_bytes": item.size_bytes}
            for item in result.files
        ]
        manifest.append({"path": "render-report.json", "sha256": sha, "size_bytes": len(report)})
        preview = files / "preview.mp4"
        if chunk.spec.adapter == "manim_code" and preview.is_file():
            if not 0 < preview.stat().st_size <= 16 * 1024 * 1024:
                raise RenderFailure("preview_size", "Animation preview exceeds its bounded size")
            raw = preview.read_bytes()
            if len(raw) < 12 or raw[4:8] != b"ftyp":
                raise RenderFailure("preview_format", "Animation preview must be an MP4")
            sha = digest(raw)
            preview.rename(files / sha[7:])
            manifest.append({"path": "preview.mp4", "sha256": sha, "size_bytes": len(raw)})
        status = {"status": "accepted", "files": manifest}
    except RenderFailure as error:
        status = {"status": "rejected", "checks": [error.check.model_dump()]}
    except Exception:
        status = {
            "status": "rejected",
            "checks": [
                {
                    "code": "render_request",
                    "passed": False,
                    "message": "Invalid sandbox render request",
                    "severity": "error",
                }
            ],
        }
    (output / "result.json").write_text(json.dumps(status))
    while not (output / "host_ack").exists():
        time.sleep(0.1)


if __name__ == "__main__":
    main()
