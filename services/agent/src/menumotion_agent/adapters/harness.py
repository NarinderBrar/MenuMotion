"""Validation inside the offline sandbox; the host never imports user code."""

import contextlib
import io
import os
import stat
from pathlib import Path

from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Adapter, Chunk, RenderResult
from menumotion_specs.models import Check

MAX_FILE = 2 * 1024 * 1024
MAX_TOTAL = 8 * 1024 * 1024
MAX_LOG = 16384


class RenderFailure(Exception):
    def __init__(self, code: str, message: str):
        self.check = Check(code=code, passed=False, message=message)
        super().__init__(message)


class BoundedLog(io.StringIO):
    def write(self, text: str) -> int:
        super().write(text[: max(0, MAX_LOG - self.tell())])
        return len(text)


def validate_outputs(result: RenderResult, output: Path) -> None:
    total = 0
    seen = set()
    for item in result.files:
        # Flat filenames avoid intermediate-directory symlink traversal entirely.
        if Path(item.path).name != item.path or item.path in {".", ".."} or item.path in seen:
            raise RenderFailure("output_path", "Output path must be a unique flat filename")
        seen.add(item.path)
        try:
            fd = os.open(output / item.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_FILE:
                    raise RenderFailure("output_size", "Output must be a bounded regular file")
                content = stream.read(MAX_FILE + 1)
        except OSError as error:
            raise RenderFailure(
                "output_file", "Output is missing or is not a regular file"
            ) from error
        total += len(content)
        if total > MAX_TOTAL or len(content) != item.size_bytes or digest(content) != item.sha256:
            raise RenderFailure("output_integrity", "Output size or checksum differs")


def execute_chunk(adapter: Adapter, chunk: Chunk, inputs: Path, output: Path) -> RenderResult:
    """Run only inside the bounded sandbox (direct calls are for trusted unit tests)."""
    logs = BoundedLog()
    try:
        if adapter.validate(chunk.spec):
            raise RenderFailure("render_spec", "Adapter rejected the render specification")
        with contextlib.redirect_stdout(logs), contextlib.redirect_stderr(logs):
            result = adapter.render(chunk, inputs, output, lambda progress: None)
        validate_outputs(result, output)
        checks = adapter.verify(result, chunk.spec)
        if any(not check.passed for check in checks):
            raise RenderFailure("render_verify", "Adapter output verification failed")
        return result.model_copy(
            update={
                "checks": checks,
                "logs": logs.getvalue(),
                "logs_digest": digest(logs.getvalue().encode()),
            }
        )
    except RenderFailure:
        raise
    except Exception as error:
        raise RenderFailure("render_failed", "Adapter execution failed") from error
