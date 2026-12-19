"""Verify the running ingest worker, frozen sources and a rejected archive; remove its fixture."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from menumotion_agent.main import Client


def get(path: str) -> Any:
    with urlopen("http://127.0.0.1:8000" + path, timeout=10) as response:
        return json.load(response)


def main() -> None:
    client = Client("local-session-creation")
    project = None
    report: dict[str, Any] = {"status": "failed"}

    def post(path: str, body: dict[str, object], key: str) -> Any:
        request = Request(
            "http://127.0.0.1:8000" + path,
            data=json.dumps(body).encode(),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-MenuMotion-Local-Request": "1",
                "Idempotency-Key": key,
            },
        )
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    try:
        project = post(
            "/v1/synthetic-projects",
            {"title": "Synthetic live safe-ingest " + uuid4().hex},
            uuid4().hex,
        )
        token = client.post("/v1/worker-sessions", {"pool": "ingest", "project_id": project["id"]})[
            "token"
        ]
        accepted_id = None
        for name, bad in [("code-canary.zip", False), ("path-attack.zip", True)]:
            raw = io.BytesIO()
            with zipfile.ZipFile(raw, "w") as archive:
                archive.writestr(
                    "../outside.txt" if bad else "model.py",
                    b"from pathlib import Path\n"
                    b'Path("MENUMOTION_MODEL_EXECUTED.txt").write_text("bad")\n',
                )
                archive.writestr("instructions.md", b"Synthetic safe-ingest worker check.")
            content = raw.getvalue()
            ticket = post(
                f"/v1/projects/{project['id']}/uploads",
                {
                    "filename": name,
                    "size_bytes": len(content),
                    "sha256": "sha256:" + hashlib.sha256(content).hexdigest(),
                },
                uuid4().hex,
            )
            with tempfile.TemporaryDirectory(prefix="menumotion-ingest-upload-") as temporary:
                path = Path(temporary) / "payload.zip"
                path.write_bytes(content)
                client.upload_file(ticket["upload_url"], path)
            upload_id = ticket["upload"]["id"]
            client.post(f"/v1/uploads/{upload_id}/complete")
            job = client.post(f"/v1/uploads/{upload_id}/ingest")
            process = subprocess.run(
                [sys.executable, "-m", "menumotion_agent.main", "--once"],
                env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "MENUMOTION_WORKER_TOKEN": token},
                capture_output=True,
                timeout=220,
            )
            if process.returncode != 0:
                raise RuntimeError("Ingest worker failed: " + process.stderr.decode()[-1500:])
            jobs = get(f"/v1/projects/{project['id']}/jobs")
            finished = next(row for row in jobs if row["id"] == job["job_id"])
            if bad:
                assert finished["status"] == "failed" and finished["error"] == "path_traversal", (
                    finished
                )
                try:
                    get(f"/v1/uploads/{upload_id}/snapshot")
                    raise AssertionError("Rejected archive unexpectedly got a snapshot")
                except HTTPError as error:
                    assert error.code == 404
            else:
                assert finished["status"] == "succeeded", finished
                snapshot = get(f"/v1/uploads/{upload_id}/snapshot")
                assert snapshot["manifest"]["code_policy"] == "stored_only"
                model = next(
                    row for row in snapshot["manifest"]["files"] if row["path"] == "model.py"
                )
                assert model["stored_only"] and snapshot["manifest"]["scan"]["status"] == "clean"
                accepted_id = snapshot["id"]
        report = {
            "status": "passed",
            "accepted_snapshot_id": accepted_id,
            "checks": [
                "http-queue-token-transfer",
                "gvisor-scan",
                "frozen-code-source",
                "rejected-archive-no-snapshot",
            ],
        }
    finally:
        if project is not None:
            for job in get(f"/v1/projects/{project['id']}/jobs"):
                if job["status"] in {"queued", "leased"}:
                    client.post(f"/v1/projects/{project['id']}/jobs/{job['id']}/cancel")
            deadline = time.monotonic() + 40
            while True:
                try:
                    request = Request(
                        f"http://127.0.0.1:8000/v1/projects/{project['id']}",
                        method="DELETE",
                        headers={"X-MenuMotion-Local-Request": "1"},
                    )
                    with urlopen(request, timeout=10):
                        break
                except HTTPError as error:
                    if error.code != 409 or time.monotonic() > deadline:
                        raise
                    time.sleep(0.2)
            report["synthetic_project_removed"] = True
        destination = Path(".cache/ingest/live-worker.json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
