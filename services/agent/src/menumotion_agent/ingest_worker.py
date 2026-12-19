"""Scoped transfers outside the offline ingest sandbox; no database credentials."""

import hashlib
import json
import re
import tempfile
import threading
from pathlib import Path

from menumotion_agent.ingest_runner import run_ingest
from menumotion_agent.main import Client


def execute_ingest(client: Client, job: dict[str, object], stop: threading.Event) -> None:
    base = f"/internal/jobs/{job['id']}"
    token = str(job["token"])
    with tempfile.TemporaryDirectory(prefix="menumotion-ingest-worker-") as directory:
        root = Path(directory)
        source, output = root / "input", root / "output"
        source.mkdir()
        output.mkdir()
        ticket = client.post(base + "/transfers", token=token)
        client.download_file(
            ticket["input_url"], source / "payload", ticket["size_bytes"], ticket["sha256"]
        )
        (source / "request.json").write_text(json.dumps({"filename": ticket["filename"]}))
        report = run_ingest(
            source, output, lambda: client.post(base + "/heartbeat", token=token), stop
        )
        if report.get("status") != "accepted":
            reason = str(report.get("reason", "ingest_failed"))
            if reason in {
                "scanner_unavailable",
                "scanner_database_stale",
                "scanner_database_unknown",
                "ingest_failed",
            }:
                raise RuntimeError("Ingest tools are unavailable; retry within queue limits")
            client.post(base + "/reject-ingest", {"reason": reason}, token=token)
            return
        client.post(base + "/ingest-manifest", report, token=token)
        sent = set()
        for file in report["files"]:
            sha = file["sha256"]
            if not isinstance(sha, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", sha) is None:
                raise RuntimeError("Invalid sandbox output hash")
            if sha in sent:
                continue
            path = output / "files" / sha[7:]
            if path.is_symlink() or not path.is_file():
                raise RuntimeError("Invalid sandbox output file")
            digest = hashlib.sha256()
            with path.open("rb") as content:
                while chunk := content.read(1024 * 1024):
                    digest.update(chunk)
            if "sha256:" + digest.hexdigest() != sha or path.stat().st_size != file["size_bytes"]:
                raise RuntimeError("Sandbox output changed after scanning")
            client.post(base + "/heartbeat", token=token)
            transfer = client.post(base + "/ingest-output/" + sha[7:], token=token)
            client.upload_file(transfer["upload_url"], path)
            sent.add(sha)
        client.post(base + "/complete-ingest", token=token)
