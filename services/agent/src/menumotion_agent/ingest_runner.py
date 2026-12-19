"""Host-side sandbox orchestration with a hard-bounded temporary output filesystem."""

import json
import os
import re
import select
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

SANDBOX_CPUS = 2


def run_ingest(
    input_directory: Path,
    output_directory: Path,
    heartbeat: Callable[[], object],
    stop: threading.Event,
    *,
    image: str = "menumotion-ingest:local",
    memory: str = "2g",
    timeout_seconds: int = 190,
    output_size: str = "1088m",
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run one sandboxed job. With `on_progress`, the sandbox's `/output/progress.json`
    (untrusted: size-capped, control characters removed) is relayed about once a second."""
    if os.getuid() == 0:
        raise RuntimeError("Run the ingest agent as a non-root user")
    runtime = subprocess.run(
        ["docker", "info", "--format", "{{json .Runtimes}}"],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if "runsc" not in json.loads(runtime.stdout):
        raise RuntimeError("Ingest requires gVisor; no standard-runtime fallback is allowed")
    name = "menumotion-ingest-" + uuid4().hex
    created = False
    process = None

    def docker(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["docker", *arguments], check=True, capture_output=True, text=True, timeout=15
        )

    def copy_file(source: str, destination: Path, limit: int) -> None:
        helper = """import os
import stat
import sys
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
info = os.fstat(fd)
limit = int(sys.argv[2])
assert stat.S_ISREG(info.st_mode) and info.st_size <= limit
count = 0
with os.fdopen(fd, 'rb') as data:
    while True:
        chunk = data.read(min(1048576, limit + 1 - count))
        if not chunk:
            break
        count += len(chunk)
        assert count <= limit
        sys.stdout.buffer.write(chunk)
"""
        with subprocess.Popen(
            ["docker", "exec", name, "python", "-I", "-c", helper, source, str(limit)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as reader:
            assert reader.stdout is not None
            started, count = time.monotonic(), 0
            try:
                with destination.open("xb") as target:
                    while True:
                        if stop.is_set() or time.monotonic() - started > 15:
                            raise RuntimeError("Output collection cancelled or timed out")
                        heartbeat()
                        if not select.select([reader.stdout], [], [], 0.2)[0]:
                            continue
                        chunk = os.read(reader.stdout.fileno(), min(1024 * 1024, limit + 1 - count))
                        if not chunk:
                            break
                        count += len(chunk)
                        if count > limit:
                            raise RuntimeError("Sandbox output exceeded its declared size")
                        target.write(chunk)
                if reader.wait(timeout=5) != 0:
                    destination.unlink(missing_ok=True)
                    raise RuntimeError("Sandbox output was absent or not a bounded regular file")
            finally:
                if reader.poll() is None:
                    reader.kill()
                reader.wait(timeout=5)

    def read_progress() -> str | None:
        reader = subprocess.run(
            ["docker", "exec", name, "head", "-c", "1024", "/output/progress.json"],
            capture_output=True,
            timeout=5,
        )
        if reader.returncode != 0:
            return None
        try:
            message = json.loads(reader.stdout.decode("utf-8"))["message"]
        except (ValueError, KeyError, TypeError):
            return None
        if not isinstance(message, str):
            return None
        return " ".join("".join(c if c.isprintable() else " " for c in message).split())[:200]

    try:
        docker(
            "create",
            "--name",
            name,
            "--pull=never",
            "--label",
            "menumotion.ingest=true",
            "--runtime",
            "runsc",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            memory,
            "--cpus",
            str(SANDBOX_CPUS),
            "--pids-limit",
            "128",
            "--tmpfs",
            "/tmp:size=64m,mode=1777,noexec,nosuid",
            "--tmpfs",
            f"/output:size={output_size},mode=1777,noexec,nosuid",
            "--ulimit",
            # RLIMIT_CPU counts CPU seconds across all threads, so a job using both
            # cores spends it twice as fast as the wall clock. The wall-clock limit
            # below still bounds every job.
            f"cpu={timeout_seconds * SANDBOX_CPUS}:{timeout_seconds * SANDBOX_CPUS}",
            "--mount",
            f"type=bind,src={input_directory.resolve()},dst=/input,readonly",
            image,
        )
        created = True
        inspected = json.loads(docker("inspect", name).stdout)[0]
        host = inspected["HostConfig"]
        environment = {entry.partition("=")[0] for entry in inspected["Config"]["Env"]}
        credential_names = {
            "DATABASE_URL",
            "S3_ACCESS_KEY",
            "S3_SECRET_KEY",
            "MENUMOTION_WORKER_TOKEN",
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
        }
        if (
            host["Runtime"] != "runsc"
            or host["NetworkMode"] != "none"
            or not host["ReadonlyRootfs"]
            or host.get("DeviceRequests")
            or host.get("Devices")
            or inspected["Config"]["User"] == "0:0"
            or environment & credential_names
        ):
            raise RuntimeError("Ingest isolation differs from required settings")
        process = subprocess.Popen(
            ["docker", "start", "--attach", name],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={"PATH": os.defpath, "LANG": "C.UTF-8"},
        )
        started, next_heartbeat = time.monotonic(), 0.0
        path = output_directory / "result.json"
        while True:
            if stop.is_set() or time.monotonic() - started > timeout_seconds:
                raise RuntimeError("Ingest cancelled or timed out")
            if time.monotonic() >= next_heartbeat:
                if on_progress is not None:
                    message = read_progress()
                    if message:
                        on_progress(message)
                heartbeat()
                next_heartbeat = time.monotonic() + 1
            size = subprocess.run(
                ["docker", "exec", name, "stat", "--format=%s", "/output/result.json"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if size.returncode == 0:
                if not size.stdout.strip().isdecimal() or int(size.stdout) > 256 * 1024:
                    raise RuntimeError("Ingest report exceeds its limit")
                copy_file("/output/result.json", path, 256 * 1024)
                break
            if process.poll() is not None:
                raise RuntimeError("Ingest exited without a report")
            stop.wait(0.2)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
            raise RuntimeError("Invalid ingest report file")
        report = json.loads(path.read_text())
        if report.get("status") == "accepted":
            files = report.get("files")
            if not isinstance(files, list) or not 1 <= len(files) <= 200:
                raise RuntimeError("Invalid output file count")
            if sum(file["size_bytes"] for file in files) > 1024 * 1024 * 1024:
                raise RuntimeError("Expanded output exceeds its limit")
            target = output_directory / "files"
            target.mkdir()
            for file in files:
                sha = file["sha256"]
                if (
                    not isinstance(sha, str)
                    or re.fullmatch(r"sha256:[0-9a-f]{64}", sha) is None
                    or not 0 <= file["size_bytes"] <= 250 * 1024 * 1024
                ):
                    raise RuntimeError("Invalid output identity or size")
                destination = target / sha[7:]
                if destination.exists():
                    continue
                heartbeat()
                copy_file("/output/files/" + sha[7:], destination, file["size_bytes"])
                if (
                    destination.is_symlink()
                    or not destination.is_file()
                    or destination.stat().st_size != file["size_bytes"]
                ):
                    raise RuntimeError("Output file differs from its declaration")
        diagnostics = output_directory / "scan-status.json"
        try:
            copy_file("/output/scan-status.json", diagnostics, 8192)
            if diagnostics.is_symlink() or diagnostics.stat().st_size > 8192:
                diagnostics.unlink()
        except RuntimeError:
            diagnostics.unlink(missing_ok=True)
        docker(
            "exec",
            name,
            "python",
            "-I",
            "-c",
            'from pathlib import Path; Path("/output/host_ack").touch()',
        )
        process.wait(timeout=5)
        (output_directory / "isolation.json").write_text(
            json.dumps(
                {
                    "runtime": host["Runtime"],
                    "network": host["NetworkMode"],
                    "read_only_root": host["ReadonlyRootfs"],
                    "user": inspected["Config"]["User"],
                    "memory_bytes": host["Memory"],
                    "image_id": inspected["Image"],
                    "device_requests": host.get("DeviceRequests"),
                    "credential_names_absent": not bool(environment & credential_names),
                    "tmpfs": host["Tmpfs"],
                    "mounts": [
                        {"destination": m["Destination"], "writable": m["RW"]}
                        for m in inspected["Mounts"]
                    ],
                },
                indent=2,
            )
        )
        return dict(report)
    finally:
        try:
            if created:
                docker("rm", "--force", name)
        finally:
            if process is not None:
                from menumotion_agent.main import stop_group

                stop_group(process)
