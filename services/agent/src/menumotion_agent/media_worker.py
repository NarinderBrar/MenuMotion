"""Prepare bounded private images using scoped transfers and the offline gVisor helper."""

import base64
import json
import tempfile
import threading
from pathlib import Path

from menumotion_agent.evidence_media import algorithm_hash
from menumotion_agent.ingest_runner import run_ingest
from menumotion_agent.main import Client


def execute_media(client: Client, job: dict[str, object], stop: threading.Event) -> None:
    base, token = f"/internal/jobs/{job['id']}", str(job["token"])
    with tempfile.TemporaryDirectory(prefix="menumotion-evidence-media-") as directory:
        root = Path(directory)
        source, output = root / "input", root / "output"
        source.mkdir()
        output.mkdir()
        ticket = client.post(base + "/transfers", token=token)
        received = set()
        for item in ticket["sources"]:
            if item["sha256"] in received:
                continue
            fresh = client.post(base + "/transfers", token=token)
            current = next(s for s in fresh["sources"] if s["source_id"] == item["source_id"])
            client.download_file(
                current["input_url"],
                source / item["sha256"][7:],
                item["size_bytes"],
                item["sha256"],
            )
            received.add(item["sha256"])
        selections = [
            {key: item[key] for key in ("sha256", "kind", "page", "box")}
            for item in ticket["sources"]
        ]
        (source / "request.json").write_text(json.dumps({"selections": selections}))
        result = run_ingest(
            source,
            output,
            lambda: client.post(base + "/heartbeat", token=token),
            stop,
            image="menumotion-evidence-media:local",
            memory="4g",
            timeout_seconds=180,
        )
        if result.get("status") != "accepted":
            raise RuntimeError("Offline evidence media preparation failed")
        report_file = next(item for item in result["files"] if item["path"] == "media-report.json")
        report = json.loads((output / "files" / report_file["sha256"][7:]).read_bytes())
        if report["algorithm_hash"] != algorithm_hash():
            raise RuntimeError("Rebuild the local evidence image after helper changes")
        hashes = {item["sha256"] for item in report["prepared"]}
        envelope = root / "envelope.json"
        envelope.write_text(
            json.dumps(
                {
                    "report": report,
                    "blobs": [
                        {
                            "sha256": sha,
                            "data": base64.b64encode(
                                (output / "files" / sha[7:]).read_bytes()
                            ).decode("ascii"),
                        }
                        for sha in sorted(hashes)
                    ],
                }
            )
        )
        fresh = client.post(base + "/transfers", token=token)
        client.upload_file(fresh["upload_url"], envelope)
        client.post(base + "/complete-media", token=token)
