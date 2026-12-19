"""Local HTTP worker for the fixed synthetic probe; no database or S3 credentials."""

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_INPUT_BYTES = 1024 * 1024
MAX_API_BYTES = 16 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


class Stopped(Exception):
    pass


class Client:
    def __init__(self, token: str):
        self.token = token
        self.opener = build_opener(ProxyHandler({}), NoRedirect)

    def post(
        self, path: str, body: dict[str, object] | None = None, token: str | None = None
    ) -> Any:
        request = Request(
            "http://127.0.0.1:8000" + path,
            method="POST",
            data=json.dumps(body or {}).encode(),
            headers={
                "Content-Type": "application/json",
                "X-MenuMotion-Local-Request": "1",
                "Authorization": "Bearer " + (token or self.token),
            },
        )
        with self.opener.open(request, timeout=5) as response:
            content = response.read(MAX_API_BYTES + 1)
            if len(content) > MAX_API_BYTES:
                raise ValueError("API response is too large")
            return json.loads(content) if content else None

    def transfer(self, url: str, content: bytes | None = None) -> bytes:
        parsed = urlsplit(url)
        if (
            (parsed.scheme, parsed.hostname, parsed.port) != ("http", "127.0.0.1", 9000)
            or parsed.username
            or parsed.fragment
        ):
            raise ValueError("Unexpected local transfer URL")
        request = Request(url, data=content, method="GET" if content is None else "PUT")
        with self.opener.open(request, timeout=5) as response:
            data = response.read(MAX_INPUT_BYTES + 1)
            if len(data) > MAX_INPUT_BYTES:
                raise ValueError("Probe input is too large")
            return bytes(data)

    @staticmethod
    def check_transfer_url(url: str) -> None:
        parsed = urlsplit(url)
        if (
            (parsed.scheme, parsed.hostname, parsed.port) != ("http", "127.0.0.1", 9000)
            or parsed.username
            or parsed.fragment
        ):
            raise ValueError("Unexpected local transfer URL")

    def download_file(self, url: str, path: Path, size: int, sha256: str) -> None:
        self.check_transfer_url(url)
        if not 0 <= size <= 250 * 1024 * 1024:
            raise ValueError("Ingest input size exceeds its limit")
        digest, count, started = hashlib.sha256(), 0, time.monotonic()
        with self.opener.open(Request(url), timeout=5) as response, path.open("xb") as target:
            while chunk := response.read(1024 * 1024):
                count += len(chunk)
                if count > size or time.monotonic() - started > 10:
                    raise ValueError("Ingest input exceeds size or transfer deadline")
                digest.update(chunk)
                target.write(chunk)
        if count != size or "sha256:" + digest.hexdigest() != sha256:
            raise ValueError("Ingest input checksum or size differs")

    def upload_file(self, url: str, path: Path) -> None:
        self.check_transfer_url(url)
        if path.stat().st_size > 250 * 1024 * 1024:
            raise ValueError("Ingest output exceeds its limit")
        with path.open("rb") as content:
            started = time.monotonic()

            def chunks() -> Any:
                while chunk := content.read(1024 * 1024):
                    if time.monotonic() - started > 10:
                        raise ValueError("Output transfer deadline exceeded")
                    yield chunk

            request = Request(
                url,
                data=chunks(),
                method="PUT",
                headers={
                    "Content-Length": str(path.stat().st_size),
                    "Content-Type": "application/octet-stream",
                },
            )
            with self.opener.open(request, timeout=5) as response:
                response.read(1024)


def stop_group(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    # Kill the group even when its leader exits before a surviving child.
    try:
        process.wait(timeout=0.2)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def run_process(
    command: list[str],
    directory: Path,
    heartbeat: Callable[[], object],
    stop: threading.Event,
    *,
    poll_seconds: float = 0.1,
    heartbeat_seconds: float = 1,
    timeout_seconds: float = 30,
) -> None:
    with subprocess.Popen(
        command,
        cwd=directory,
        start_new_session=True,
        env={"PATH": os.defpath, "LANG": "C.UTF-8"},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as process:
        started = time.monotonic()
        next_heartbeat = started
        try:
            while process.poll() is None:
                if stop.is_set() or time.monotonic() - started > timeout_seconds:
                    raise Stopped("Worker stopped or adapter deadline exceeded")
                if time.monotonic() >= next_heartbeat:
                    heartbeat()
                    next_heartbeat = time.monotonic() + heartbeat_seconds
                stop.wait(poll_seconds)
            if process.returncode != 0:
                raise RuntimeError("Synthetic probe failed")
            if stop.is_set():
                raise Stopped("Worker stopped")
            heartbeat()
        finally:
            stop_group(process)


def run_once(client: Client, stop: threading.Event) -> bool:
    job = client.post("/internal/lease")
    if job is None:
        return False
    if job["kind"] not in {
        "synthetic_probe",
        "render_chunk",
        "compose_video",
        "lab_thumbnail",
        "safe_ingest",
        "parse_sources",
        "prepare_evidence_media",
        "ai_voice",
    }:
        raise ValueError("Unsupported job kind")
    base = f"/internal/jobs/{job['id']}"
    token = job["token"]
    try:
        if job["kind"] == "compose_video":
            from menumotion_agent.compose_worker import execute_composition

            execute_composition(client, job, stop)
            return True
        if job["kind"] == "render_chunk":
            from menumotion_agent.render_worker import execute_render

            execute_render(client, job, stop)
            return True
        if job["kind"] == "lab_thumbnail":
            from menumotion_agent.lab_thumbnail_worker import execute_lab_thumbnail

            execute_lab_thumbnail(client, job, stop)
            return True
        if job["kind"] == "prepare_evidence_media":
            from menumotion_agent.media_worker import execute_media

            execute_media(client, job, stop)
            return True
        if job["kind"] == "parse_sources":
            from menumotion_agent.parsing_worker import execute_parsing

            execute_parsing(client, job, stop)
            return True
        if job["kind"] == "ai_voice":
            from menumotion_agent.voice_worker import execute_voice

            execute_voice(client, job, stop)
            return True
        if job["kind"] == "safe_ingest":
            from menumotion_agent.ingest_worker import execute_ingest

            execute_ingest(client, job, stop)
            return True
        urls = client.post(base + "/transfers", token=token)
        with tempfile.TemporaryDirectory(prefix="menumotion-probe-") as scratch:
            root = Path(scratch)
            (root / "spec.json").write_text(json.dumps(job["spec"]))
            if urls["input_url"] is not None:
                (root / "input.bin").write_bytes(client.transfer(urls["input_url"]))
            run_process(
                [sys.executable, "-I", str(Path(__file__).with_name("probe.py"))],
                root,
                lambda: client.post(base + "/heartbeat", token=token),
                stop,
            )
            content = (root / "output.json").read_bytes()
            if len(content) > 65536 or stop.is_set():
                raise Stopped("Result unavailable or worker stopped")
            # Fresh URLs prevent a long adapter run from using an expired PUT capability.
            urls = client.post(base + "/transfers", token=token)
            client.transfer(urls["upload_url"], content)
            client.post(
                base + "/complete", {"sha256": hashlib.sha256(content).hexdigest()}, token=token
            )
    except Exception as error:
        try:
            if job["kind"] == "render_chunk":
                from menumotion_agent.adapters.harness import RenderFailure
                from menumotion_specs.models import Check

                check = (
                    error.check
                    if isinstance(error, RenderFailure)
                    else Check(code="render_failed", passed=False, message="CPU render failed")
                )
                client.post(base + "/fail-render", check.model_dump(mode="json"), token=token)
            elif job["kind"] == "lab_thumbnail":
                from menumotion_agent.lab_thumbnail import ThumbnailFailure, failure_check

                code = error.code if isinstance(error, ThumbnailFailure) else "lab_render"
                client.post(base + "/fail-lab-thumbnail", failure_check(code), token=token)
            else:
                client.post(base + "/fail", token=token)
        except Exception:
            # Lease expiry recovers work if the failure report itself is lost.
            pass
        raise
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    stop = threading.Event()

    def shutdown(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    client = Client(os.environ["MENUMOTION_WORKER_TOKEN"])
    while not stop.is_set():
        try:
            run_once(client, stop)
        except HTTPError as error:
            if error.code != 401:
                raise
            # The session expired or its project was deleted. Exit quietly; the
            # run_worker wrapper starts a new worker with a fresh session token.
            print("Worker session ended (401); exiting for a fresh token.", file=sys.stderr)
            return
        if args.once:
            break
        stop.wait(1)


if __name__ == "__main__":
    main()
