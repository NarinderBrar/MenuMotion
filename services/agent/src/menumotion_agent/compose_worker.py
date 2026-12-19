"""Scoped composition transfers and the existing mandatory gVisor runner."""

import base64
import json
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from menumotion_agent.adapters.reference import digest
from menumotion_agent.composition import MAX_OUTPUT, Composition
from menumotion_agent.ingest_runner import run_ingest
from menumotion_agent.main import Client, Stopped


def execute_composition(client: Client, job: dict[str, Any], stop: threading.Event) -> None:
    base, token = f"/internal/jobs/{job['id']}", str(job["token"])
    ticket = client.post(base + "/transfers", token=token)
    request = Composition.model_validate(ticket["composition"])
    with tempfile.TemporaryDirectory(prefix="menumotion-compose-") as directory:
        root = Path(directory)
        if (
            shutil.disk_usage(root).free
            < sum(item.size_bytes for item in request.inputs) + 2 * MAX_OUTPUT
        ):
            raise ValueError("Not enough local disk space for composition inputs and output")
        inputs, output = root / "input", root / "output"
        inputs.mkdir()
        output.mkdir()
        (inputs / "request.json").write_text(request.model_dump_json())
        if len(ticket["inputs"]) != len(request.inputs):
            raise ValueError("Composition transfer set differs")
        refreshed = beat = time.monotonic()
        fresh = ticket
        for binding in request.inputs:
            # Refresh in batches so large frame sets cannot use expired URLs.
            if time.monotonic() - refreshed >= 5:
                fresh = client.post(base + "/transfers", token=token)
                refreshed = time.monotonic()
            transfer = next(item for item in fresh["inputs"] if item["name"] == binding.name)
            if transfer["sha256"] != binding.sha256 or transfer["size_bytes"] != binding.size_bytes:
                raise ValueError("Composition transfer identity differs")
            client.download_file(
                transfer["url"], inputs / binding.name, binding.size_bytes, binding.sha256
            )
            # Every few seconds, not per file: thousands of frames meant thousands of
            # heartbeats. The 30 s lease leaves ample margin.
            if time.monotonic() - beat >= 5:
                client.post(base + "/heartbeat", token=token)
                beat = time.monotonic()
        report = run_ingest(
            inputs,
            output,
            lambda: client.post(base + "/heartbeat", token=token),
            stop,
            image="menumotion-compose:local",
            # A 180 s video at final quality needed ~1,700 s under gVisor; videos may run
            # 480 s (2026-11-15), so use the queue's one-hour ceiling less a margin.
            memory="4g",
            timeout_seconds=3500,
            output_size="256m",
        )
        if stop.is_set():
            raise Stopped("Composition stopped")
        if report.get("status") != "accepted":
            error = report.get("error")
            detail = (
                " ".join("".join(c if c.isprintable() else " " for c in error).split())[:300]
                if isinstance(error, str)
                else "no detail"
            )
            raise Stopped(f"Composition rejected: {detail}")
        envelope = {}
        for item in report["files"]:
            if (
                item["path"] not in ("video.mp4", "captions.vtt", "composition.json")
                or item["size_bytes"] > MAX_OUTPUT
            ):
                raise ValueError("Composition output manifest differs")
            raw = (output / "files" / item["sha256"][7:]).read_bytes()
            if digest(raw) != item["sha256"]:
                raise ValueError("Composition output identity differs")
            envelope[item["path"]] = base64.b64encode(raw).decode("ascii")
        path = root / "envelope.json"
        path.write_text(json.dumps(envelope))
        fresh = client.post(base + "/transfers", token=token)
        client.upload_file(fresh["upload_url"], path)
        client.post(base + "/complete-composition", token=token)
