"""Verify anchored search and cross-snapshot cache reuse through real local workers."""

import io
import json
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.check_parsing import POLICY


def api(path: str, body: object = None, method: str = "GET", key: str | None = None) -> Any:
    headers = {"X-MenuMotion-Local-Request": "1"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Idempotency-Key"] = key
    request = Request(
        "http://127.0.0.1:8000" + path,
        method=method,
        headers=headers,
        data=json.dumps(body).encode() if body is not None else None,
    )
    with urlopen(request, timeout=15) as response:
        return json.load(response) if response.status != 204 else None


def one_page_pdf(sentence: str = "Synthetic Janus particle feedback.") -> bytes:
    escaped = sentence.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    text = b"BT /F1 18 Tf 50 700 Td (" + escaped.encode("ascii") + b") Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(text)).encode() + b" >>\nstream\n" + text + b"\nendstream",
    ]
    raw = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, value in enumerate(objects, 1):
        offsets.append(len(raw))
        raw.extend(f"{index} 0 obj\n".encode() + value + b"\nendobj\n")
    xref = len(raw)
    raw.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        raw.extend(f"{offset:010d} 00000 n \n".encode())
    raw.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(raw)


def main() -> None:
    import hashlib

    project = api(
        "/v1/synthetic-projects",
        {"title": "Synthetic live parsing " + uuid4().hex},
        "POST",
        uuid4().hex,
    )
    project_id = project["id"]
    report: dict[str, Any] = {"status": "failed"}

    def worker(pool: str) -> None:
        token = api("/v1/worker-sessions", {"pool": pool, "project_id": project_id}, "POST")[
            "token"
        ]
        process = subprocess.run(
            [sys.executable, "-m", "menumotion_agent.main", "--once"],
            capture_output=True,
            timeout=260,
            env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "MENUMOTION_WORKER_TOKEN": token},
        )
        if process.returncode != 0:
            raise RuntimeError("Local parsing worker failed: " + process.stderr.decode()[-1200:])

    try:
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("paper.pdf", one_page_pdf())
            archive.writestr("data.csv", "particle_id,speed_um_per_s\n1,5\n2,7\n")
            archive.writestr("instructions.md", "### data.csv\nspeed_um_per_s: speed in μm/s.\n")
        content = packed.getvalue()
        for repetition in range(2):
            ticket = api(
                f"/v1/projects/{project_id}/uploads",
                {
                    "filename": "synthetic.zip",
                    "size_bytes": len(content),
                    "sha256": "sha256:" + hashlib.sha256(content).hexdigest(),
                },
                "POST",
                uuid4().hex,
            )
            with urlopen(Request(ticket["upload_url"], data=content, method="PUT"), timeout=10):
                pass
            upload_id = ticket["upload"]["id"]
            api(f"/v1/uploads/{upload_id}/complete", {}, "POST")
            api(f"/v1/uploads/{upload_id}/ingest", {}, "POST")
            worker("ingest")
            job = api(f"/v1/uploads/{upload_id}/parse", POLICY, "POST")
            worker("cpu")
            jobs = api(f"/v1/projects/{project_id}/jobs")
            assert (
                next(item for item in jobs if item["id"] == job["job_id"])["status"] == "succeeded"
            )
            profiles = api(f"/v1/projects/{project_id}/profiles")
            if repetition == 0:
                assert len(profiles) == 3
                assert all(not item["cache_hit"] for item in profiles)
                results = api(f"/v1/projects/{project_id}/search?q=particle")
                pdf_ids = {
                    item["source_item_id"] for item in profiles if item["report"]["kind"] == "pdf"
                }
                assert any(
                    item["source_item_id"] in pdf_ids and item["anchor"]["page"] == 1
                    for item in results
                )
            else:
                assert len(profiles) == 6 and sum(item["cache_hit"] for item in profiles) == 3
        report = {
            "status": "passed",
            "checks": [
                "real-pdf-csv-parsing",
                "anchored-postgres-search",
                "cross-snapshot-cache-hits",
            ],
        }
    finally:
        for job in api(f"/v1/projects/{project_id}/jobs"):
            if job["status"] in {"queued", "leased"}:
                api(f"/v1/projects/{project_id}/jobs/{job['id']}/cancel", {}, "POST")
        deadline = time.monotonic() + 40
        while True:
            try:
                api(f"/v1/projects/{project_id}", method="DELETE")
                break
            except HTTPError as error:
                if error.code != 409 or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        report["synthetic_project_removed"] = True
        output = Path(".cache/parsing/live-worker.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
