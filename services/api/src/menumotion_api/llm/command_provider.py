"""Trusted host wrappers using the ProviderRequest/ProviderResponse JSON protocol."""

import os
import selectors
import signal
import subprocess
import tempfile
import time

from pydantic import ValidationError

from menumotion_api.llm.types import MAX_BYTES, ProviderFailure, ProviderRequest, ProviderResponse


class CommandProvider:
    """A wrapper translates this protocol into its agent's native CLI or SDK.

    Commands are administrator configuration, never user input. A scratch cwd
    isolates project discovery; it is not an OS sandbox. Wrappers must enforce
    the request's no-tools policy and resource limits on the underlying agent.
    """

    def __init__(self, command: tuple[str, ...], *, network: bool = True):
        if not command or any(not arg or "\0" in arg for arg in command):
            raise ValueError("A nonempty command argument list is required")
        self.command, self.network = command, network

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        if request.tools or request.tool_choice != "none":
            raise ValueError("Tools are disabled")
        with tempfile.TemporaryDirectory(prefix="menumotion-agent-") as scratch:
            raw = run_command(
                self.command, request.model_dump_json().encode(), request.timeout_seconds, scratch
            )
        try:
            response = ProviderResponse.model_validate_json(bytes(raw), strict=True)
        except (ValidationError, ValueError):
            raise ProviderFailure(sent=True) from None
        return response


def run_command(command: tuple[str, ...], payload: bytes, timeout: int, directory: str) -> bytes:
    """Exchange bounded stdout with a process and stop its group on completion."""
    with tempfile.TemporaryFile() as stdin:
        stdin.write(payload)
        stdin.seek(0)
        try:
            process = subprocess.Popen(
                command,
                stdin=stdin,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=directory,
                start_new_session=True,
            )
        except OSError:
            raise ProviderFailure(sent=False) from None
        deadline = time.monotonic() + timeout
        try:
            assert process.stdout is not None
            raw = bytearray()
            with process.stdout, selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise ProviderFailure(sent=True, retryable=True)
                    chunk = os.read(process.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    raw.extend(chunk)
                    # Escaped JSON output can be several times MAX_BYTES.
                    if len(raw) > 8 * MAX_BYTES:
                        raise ProviderFailure(sent=True)
            code = process.wait(timeout=max(0, deadline - time.monotonic()))
            if code != 0:
                raise ProviderFailure(sent=True)
        except subprocess.TimeoutExpired:
            raise ProviderFailure(sent=True, retryable=True) from None
        finally:
            # Also stop descendants that outlive the wrapper.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    return bytes(raw)
