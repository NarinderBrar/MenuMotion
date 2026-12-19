"""Local-only render mode without the sandbox (owner request, 2026-11-21; token plan
Step 6).

With MENUMOTION_RENDER_MODE=host, Manim and Blender renders run as a child process on the
owner's machine instead of a gVisor container: faster, no image rebuilds or
fingerprints for render changes, and Blender can use the GPU.

Risk the owner accepts for local development: generated Python runs as the owner's
user, with the owner's files and network. The static allowlists (check_code,
check_blender_code) are the only guard. Host mode is therefore off by default,
refused outside a local environment, and never meant for other people's papers.
Production keeps the sandbox (architecture decision 7).

What stays without a sandbox: the same sandbox entry point and output protocol, a
fresh working folder per job, a wall-clock timeout, output size limits and a kill of
the whole process group on timeout or cancel.
"""

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

RENDER_IMAGES = {
    "menumotion-manim:local",
    "menumotion-blender:local",
    "menumotion-matplotlib:local",
    "menumotion-render:local",
}
DEFAULT_TIMEOUT_SECONDS = 900
MAX_REPORT_BYTES = 256 * 1024


class HostModeRefused(RuntimeError):
    """Host rendering was requested outside a local environment."""


def render_mode() -> str:
    """'host' or 'sandbox' (the default). Host mode is refused outside local use."""
    mode = os.environ.get("MENUMOTION_RENDER_MODE", "sandbox").strip().lower()
    if mode not in {"sandbox", "host"}:
        raise HostModeRefused("MENUMOTION_RENDER_MODE must be 'sandbox' or 'host'")
    if mode == "host" and os.environ.get("MENUMOTION_ENVIRONMENT", "local") != "local":
        raise HostModeRefused("Host rendering is for local development only")
    return mode


def uses_host(image: str) -> bool:
    """Host mode applies to render images only; ingest and parsing stay sandboxed."""
    return image in RENDER_IMAGES and render_mode() == "host"


def _size_limit(output_size: str) -> int:
    match = re.fullmatch(r"(\d+)([kmg]?)", output_size.strip().lower())
    if match is None:
        raise ValueError("Output size must look like 16m")
    return int(match[1]) * {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}[match[2]]


def blender_home() -> Path | None:
    """The pinned Blender unpacked by `make host-render-setup`, if present."""
    configured = os.environ.get("MENUMOTION_BLENDER_HOME")
    if configured:
        return Path(configured)
    root = Path(__file__).resolve().parents[4] / ".cache" / "blender"
    found = sorted(root.glob("blender-4.5.*-linux-x64"))
    return found[-1] if found else None


def run_host(
    input_directory: Path,
    output_directory: Path,
    heartbeat: Callable[[], object],
    stop: threading.Event,
    *,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    output_size: str = "40m",
    **_: Any,
) -> dict[str, Any]:
    """Run one render through the sandbox entry point as a host child process. Returns
    the same report as `run_ingest`, with files at `output_directory/files/<sha>`."""
    render_mode()  # refuses outside local use
    limit = _size_limit(output_size)
    timeout = max(timeout_seconds, int(os.environ.get("MENUMOTION_HOST_TIMEOUT", "0") or 0))
    output_directory.mkdir(parents=True, exist_ok=True)
    environment = {
        **os.environ,
        "MENUMOTION_SANDBOX_INPUT": str(input_directory.resolve()),
        "MENUMOTION_SANDBOX_OUTPUT": str(output_directory.resolve()),
        "MENUMOTION_RENDER_MODE": "host",
        # Blender uses the GPU when one is available (logged in its report).
        "MENUMOTION_BLENDER_DEVICE": os.environ.get("MENUMOTION_BLENDER_DEVICE", "GPU"),
    }
    home = blender_home()
    if home is not None:
        environment["PATH"] = f"{home}{os.pathsep}{environment.get('PATH', os.defpath)}"
    # Credentials never reach generated code.
    for name in (
        "DATABASE_URL",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "MENUMOTION_WORKER_TOKEN",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
    ):
        environment.pop(name, None)
    process = subprocess.Popen(
        [sys.executable, "-m", "menumotion_agent.adapters.sandbox"],
        cwd=output_directory,
        env=environment,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    result_path = output_directory / "result.json"
    started, next_heartbeat = time.monotonic(), 0.0
    try:
        while not result_path.exists():
            if stop.is_set() or time.monotonic() - started > timeout:
                raise RuntimeError("Host render cancelled or timed out")
            if process.poll() is not None and not result_path.exists():
                raise RuntimeError("Host render exited without a report")
            if time.monotonic() >= next_heartbeat:
                heartbeat()
                next_heartbeat = time.monotonic() + 1
            stop.wait(0.2)
        # The report is written in one call; give the writer a moment to finish.
        time.sleep(0.05)
        if result_path.stat().st_size > MAX_REPORT_BYTES:
            raise RuntimeError("Host render report exceeds its limit")
        report: dict[str, Any] = json.loads(result_path.read_text())
        (output_directory / "host_ack").touch()
        process.wait(timeout=10)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
    if report.get("status") == "accepted":
        files = report.get("files")
        if not isinstance(files, list) or not 1 <= len(files) <= 200:
            raise RuntimeError("Invalid output file count")
        if sum(int(file["size_bytes"]) for file in files) > limit:
            raise RuntimeError("Host render output exceeds its limit")
        for file in files:
            sha = file["sha256"]
            if not isinstance(sha, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", sha) is None:
                raise RuntimeError("Invalid output identity")
            path = output_directory / "files" / sha[7:]
            if path.is_symlink() or not path.is_file() or path.stat().st_size != file["size_bytes"]:
                raise RuntimeError("Output file differs from its declaration")
    (output_directory / "isolation.json").write_text(json.dumps({"render_mode": "host"}))
    return report


def run_render(
    input_directory: Path,
    output_directory: Path,
    heartbeat: Callable[[], object],
    stop: threading.Event,
    *,
    image: str,
    **options: Any,
) -> dict[str, Any]:
    """The render entry point: host mode for render images when enabled, otherwise the
    gVisor sandbox exactly as before."""
    if uses_host(image):
        return run_host(input_directory, output_directory, heartbeat, stop, **options)
    from menumotion_agent.ingest_runner import run_ingest

    return run_ingest(input_directory, output_directory, heartbeat, stop, image=image, **options)
