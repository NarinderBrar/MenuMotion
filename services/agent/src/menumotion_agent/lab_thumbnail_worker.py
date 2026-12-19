"""Host side of `lab_thumbnail` jobs: scoped transfers in, gVisor capture, envelope out."""

import base64
import json
import tempfile
import threading
from pathlib import Path

from menumotion_agent.ingest_runner import run_ingest
from menumotion_agent.lab_thumbnail import ThumbnailFailure, sha256, validate_png
from menumotion_agent.main import Client, Stopped

LABSHOT_IMAGE = "menumotion-labshot:local"
LABSHOT_TIMEOUT_SECONDS = 60
LABSHOT_JOB_TIMEOUT_SECONDS = 150


def execute_lab_thumbnail(client: Client, job: dict[str, object], stop: threading.Event) -> None:
    base, token = f"/internal/jobs/{job['id']}", str(job["token"])
    ticket = client.post(base + "/transfers", token=token)
    request = ticket["request"]
    with tempfile.TemporaryDirectory(prefix="menumotion-labshot-") as directory:
        root = Path(directory)
        inputs, output = root / "input", root / "output"
        inputs.mkdir()
        output.mkdir()
        bindings = request["results"]
        transfers = ticket.get("inputs", [])
        if not isinstance(transfers, list) or len(transfers) != len(bindings):
            raise ThumbnailFailure("lab_request")
        for transfer in transfers:
            binding = bindings.get(transfer["dataset_id"])
            if binding is None or binding["sha256"] != transfer["sha256"]:
                raise ThumbnailFailure("lab_request")
            client.download_file(
                transfer["url"], inputs / binding["file"], transfer["size_bytes"], binding["sha256"]
            )
        (inputs / "request.json").write_text(json.dumps(request))
        try:
            report = run_ingest(
                inputs,
                output,
                lambda: client.post(base + "/heartbeat", token=token),
                stop,
                image=LABSHOT_IMAGE,
                memory="1g",
                timeout_seconds=LABSHOT_TIMEOUT_SECONDS,
                output_size="16m",
            )
        except Exception as error:
            raise ThumbnailFailure("lab_sandbox") from error
        if report.get("status") != "accepted":
            checks = report.get("checks") or [{}]
            raise ThumbnailFailure(str(checks[0].get("code", "lab_render")))
        files = {item["path"]: item for item in report["files"]}
        if set(files) != {"thumbnail.png", "report.json"}:
            raise ThumbnailFailure("lab_output")
        blobs = {}
        for name, item in files.items():
            data = (output / "files" / item["sha256"][7:]).read_bytes()
            if sha256(data) != item["sha256"]:
                raise ThumbnailFailure("lab_output")
            blobs[name] = data
        validate_png(blobs["thumbnail.png"])
        if stop.is_set():
            raise Stopped("Lab thumbnail cancelled")
        envelope = root / "envelope.json"
        envelope.write_text(
            json.dumps(
                {
                    "report": json.loads(blobs["report.json"]),
                    "png": base64.b64encode(blobs["thumbnail.png"]).decode("ascii"),
                }
            )
        )
        fresh = client.post(base + "/transfers", token=token)
        client.upload_file(fresh["upload_url"], envelope)
        client.post(base + "/complete-lab-thumbnail", token=token)
