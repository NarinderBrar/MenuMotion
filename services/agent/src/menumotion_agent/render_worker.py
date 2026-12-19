"""Scoped render transfers and offline CPU execution, with no worker credentials in the sandbox."""

import base64
import json
import tempfile
import threading
from pathlib import Path

from menumotion_agent.adapters.harness import RenderFailure
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter
from menumotion_agent.adapters.sandbox import (
    MANIM_MEMORY,
    MANIM_TIMEOUT_SECONDS,
    SANDBOX_IMAGES,
    get_adapter,
)
from menumotion_agent.adapters.sdk import Chunk, RenderResult
from menumotion_agent.host_runner import run_render, uses_host
from menumotion_agent.main import Client, Stopped
from menumotion_specs.models import Check


def execute_render(client: Client, job: dict[str, object], stop: threading.Event) -> None:
    base, token = f"/internal/jobs/{job['id']}", str(job["token"])
    ticket = client.post(base + "/transfers", token=token)
    chunk = Chunk.model_validate(ticket["chunk"])
    adapter = get_adapter(chunk.spec.adapter)
    if adapter.validate(chunk.spec):
        raise RenderFailure("render_spec", "Adapter rejected the render specification")
    with tempfile.TemporaryDirectory(prefix="menumotion-render-") as directory:
        root = Path(directory)
        inputs, output = root / "input", root / "output"
        inputs.mkdir()
        output.mkdir()
        (inputs / "request.json").write_text(chunk.model_dump_json())
        transfers = ticket.get("inputs", [])
        if not isinstance(transfers, list) or len(transfers) != len(chunk.spec.inputs):
            raise RenderFailure("render_spec", "Input transfer bindings differ")
        for transfer, binding in zip(transfers, chunk.spec.inputs, strict=True):
            if transfer["name"] != binding.name or transfer["sha256"] != binding.sha256:
                raise RenderFailure("render_spec", "Input transfer identity differs")
            client.download_file(
                transfer["url"], inputs / binding.name, transfer["size_bytes"], binding.sha256
            )
        try:
            report = run_render(
                inputs,
                output,
                lambda: client.post(base + "/heartbeat", token=token),
                stop,
                image=SANDBOX_IMAGES[chunk.spec.adapter],
                memory="3g"
                if chunk.spec.adapter in {"blender", "blender_code"}
                else MANIM_MEMORY
                if chunk.spec.adapter in {"manim", "manim_code"}
                else "512m",
                timeout_seconds=MANIM_TIMEOUT_SECONDS
                if chunk.spec.adapter in {"manim", "manim_code", "blender", "blender_code"}
                else 45,
                output_size="16m",
            )
        except Exception as error:
            raise RenderFailure(
                "render_sandbox", "CPU sandbox unavailable, stopped or timed out"
            ) from error
        if report.get("status") != "accepted":
            checks = report.get("checks", [])
            if checks:
                check = Check.model_validate(checks[0])
                raise RenderFailure(check.code, check.message)
            raise RenderFailure("render_failed", "CPU render did not pass validation")
        entry = next(item for item in report["files"] if item["path"] == "render-report.json")
        result = RenderResult.model_validate_json(
            (output / "files" / entry["sha256"][7:]).read_bytes()
        )
        # Which way it ran is kept on the artifact (token plan 6.6): host or sandbox.
        result = result.model_copy(
            update={
                "tool_versions": {
                    **result.tool_versions,
                    "render_mode": "host"
                    if uses_host(SANDBOX_IMAGES[chunk.spec.adapter])
                    else "sandbox",
                }
            }
        )
        if isinstance(adapter, MatplotlibAdapter):
            verifier = MatplotlibAdapter(inputs)
            if any(not check.passed for check in verifier.verify(result, chunk.spec)):
                raise RenderFailure("render_verify", "Adapter output verification failed")
        if stop.is_set():
            raise Stopped("Render cancelled")
        envelope = root / "envelope.json"
        envelope.write_text(
            json.dumps(
                {
                    "result": result.model_dump(mode="json"),
                    "blobs": [
                        {
                            "sha256": item.sha256,
                            "data": base64.b64encode(
                                (output / "files" / item.sha256[7:]).read_bytes()
                            ).decode("ascii"),
                        }
                        for item in result.files
                    ],
                }
            )
        )
        fresh = client.post(base + "/transfers", token=token)
        client.upload_file(fresh["upload_url"], envelope)
        client.post(base + "/complete-render", token=token)
