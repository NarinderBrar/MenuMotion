"""Parse accepted source snapshots with scoped transfers and an offline CPU sandbox."""

import json
import tempfile
import threading
from pathlib import Path

from menumotion_agent.ingest_runner import run_ingest
from menumotion_agent.main import Client


def execute_parsing(client: Client, job: dict[str, object], stop: threading.Event) -> None:
    base = f"/internal/jobs/{job['id']}"
    token = str(job["token"])
    with tempfile.TemporaryDirectory(prefix="menumotion-parser-worker-") as directory:
        root = Path(directory)
        source, output = root / "input", root / "output"
        source.mkdir()
        output.mkdir()
        ticket = client.post(base + "/transfers", token=token)
        received = set()
        for item in ticket["sources"]:
            # Markdown remains available as unit-dictionary context for uncached CSVs.
            if item["sha256"] not in received and (
                item["cached_report"] is None or item["path"].lower().endswith(".md")
            ):
                fresh = client.post(base + "/transfers", token=token)
                current = next(
                    candidate
                    for candidate in fresh["sources"]
                    if candidate["source_id"] == item["source_id"]
                )
                client.download_file(
                    current["input_url"],
                    source / item["sha256"][7:],
                    item["size_bytes"],
                    item["sha256"],
                )
                received.add(item["sha256"])
        (source / "request.json").write_text(
            json.dumps(
                {
                    "sources": ticket["sources"],
                    "policy": ticket["policy"],
                    "runtime_version": ticket["runtime_version"],
                }
            )
        )
        status: dict[str, str] = {}

        def heartbeat() -> None:
            message = status.pop("message", None)
            client.post(base + "/heartbeat", {"progress": message} if message else {}, token=token)

        result = run_ingest(
            source,
            output,
            heartbeat,
            stop,
            on_progress=lambda message: status.__setitem__("message", message),
            image="menumotion-parser:local",
            memory="4g",
            timeout_seconds=250,
        )
        if result.get("status") != "accepted":
            raise RuntimeError("Offline parser failed: " + str(result.get("error_type", "unknown")))
        report = output / "files" / result["files"][0]["sha256"][7:]
        fresh = client.post(base + "/transfers", token=token)
        client.upload_file(fresh["upload_url"], report)
        client.post(base + "/complete-parse", token=token)
