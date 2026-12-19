"""Run the Kokoro AI voice sandbox for one ai_voice job (no network, gVisor)."""

import base64
import hashlib
import json
import tempfile
import threading
from pathlib import Path
from typing import Any

from menumotion_agent.ingest_runner import run_ingest


def execute_voice(client: Any, job: dict[str, Any], stop: threading.Event) -> None:
    base = f"/internal/jobs/{job['id']}"
    token = job["token"]
    ticket = client.post(base + "/transfers", token=token)
    with tempfile.TemporaryDirectory(prefix="menumotion-voice-") as scratch:
        root = Path(scratch)
        inputs, output = root / "input", root / "output"
        inputs.mkdir()
        output.mkdir()
        (inputs / "request.json").write_text(json.dumps(ticket["request"]))
        report = run_ingest(
            inputs,
            output,
            lambda: client.post(base + "/heartbeat", token=token),
            stop,
            image="menumotion-tts:local",
            memory="3g",
            timeout_seconds=880,
            output_size="160m",
        )
        if report.get("status") != "accepted" or stop.is_set():
            raise RuntimeError("AI voice rejected: " + str(report.get("error_type", "unknown")))
        envelope = {}
        for item in report["files"]:
            if item["path"] not in ("voice.wav", "voice.json"):
                raise ValueError("AI voice output manifest differs")
            raw = (output / "files" / item["sha256"][7:]).read_bytes()
            if "sha256:" + hashlib.sha256(raw).hexdigest() != item["sha256"]:
                raise ValueError("AI voice output identity differs")
            envelope[item["path"]] = base64.b64encode(raw).decode("ascii")
        path = root / "envelope.json"
        path.write_text(json.dumps(envelope))
        fresh = client.post(base + "/transfers", token=token)
        client.upload_file(fresh["upload_url"], path)
        client.post(base + "/complete-voice", token=token)
