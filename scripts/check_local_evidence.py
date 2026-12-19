"""Real ingest/parsing → frozen intake → private evidence preview, with no model calls."""

import argparse
import hashlib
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
from uuid import UUID, uuid4

from menumotion_specs import verify_content_hash
from menumotion_specs.models import EvidencePack, ResearchBrief
from scripts.check_local_parsing import api, one_page_pdf


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-model")
    parser.add_argument("--include-page-image", action="store_true")
    args = parser.parse_args()
    if args.include_page_image and not args.local_model:
        raise ValueError("Image inference requires an explicitly selected installed vision model")
    project = api(
        "/v1/synthetic-projects",
        {"title": "Synthetic evidence smoke " + uuid4().hex},
        "POST",
        uuid4().hex,
    )
    identity = project["id"]
    report: dict[str, Any] = {"status": "failed", "provider_calls": False}
    try:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(
                "manuscript.pdf",
                one_page_pdf(
                    "Artificial trajectories test a feedback model. "
                    "We simulate planar particles. The synthetic mean speed is 6 um/s. "
                    "No experiment was performed."
                )
                if args.local_model
                else one_page_pdf(),
            )
            archive.writestr("data.csv", "particle_id,speed_um_per_s\n1,5\n2,7\n")
            archive.writestr(
                "instructions.md",
                (
                    "## Video\nDescribe synthetic results.\n## Lab\n"
                    "Explore supplied model-output CSVs.\n"
                ),
            )
        content = buffer.getvalue()
        ticket = api(
            f"/v1/projects/{identity}/uploads",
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
        upload = ticket["upload"]["id"]
        api(f"/v1/uploads/{upload}/complete", {}, "POST")
        api(f"/v1/projects/{identity}/intake", {"upload_id": upload}, "POST")
        for pool in ("ingest", "cpu"):
            token = api("/v1/worker-sessions", {"pool": pool, "project_id": identity}, "POST")[
                "token"
            ]
            process = subprocess.run(
                [sys.executable, "-m", "menumotion_agent.main", "--once"],
                capture_output=True,
                timeout=270,
                env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "MENUMOTION_WORKER_TOKEN": token},
            )
            assert process.returncode == 0, process.stderr.decode()[-2000:]
        intake = api(f"/v1/projects/{identity}/intake")
        assert intake["status"] == "needs_input" and intake["report"]["ready"]
        # The author starts round 1; planning never starts by itself.
        intake = api(
            f"/v1/projects/{identity}/intake/start", {"revision": intake["revision"]}, "POST"
        )
        assert intake["status"] == "frozen"
        body = {"intake_id": intake["planning_request"]["intake_id"]}
        manuscript = next(
            item for item in intake["report"]["files"] if item["role"] == "manuscript"
        )
        media_body = {
            **body,
            "selections": [{"source_id": manuscript["source_id"], "kind": "page", "page": 1}],
        }
        media_path = f"/v1/projects/{identity}/evidence-media"
        media_job = api(media_path, media_body, "POST")
        token = api("/v1/worker-sessions", {"pool": "cpu", "project_id": identity}, "POST")["token"]
        process = subprocess.run(
            [sys.executable, "-m", "menumotion_agent.main", "--once"],
            capture_output=True,
            timeout=210,
            env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "MENUMOTION_WORKER_TOKEN": token},
        )
        assert process.returncode == 0, process.stderr.decode()[-2000:]
        media = api(media_path + "/" + media_job["job_id"])
        assert len(media["items"]) == 1
        image_url = "http://127.0.0.1:8000" + media_path + "/" + media_job["job_id"] + "/0"
        with urlopen(image_url, timeout=5) as response:
            image = response.read(8 * 1024 * 1024 + 1)
            assert response.headers["cache-control"] == "no-store"
        assert (
            "sha256:" + hashlib.sha256(image).hexdigest() == media["items"][0]["document"]["sha256"]
        )
        assert api(media_path, media_body, "POST")["job_id"] == media_job["job_id"]
        key = uuid4().hex
        path = f"/v1/projects/{identity}/evidence-packs"
        result = api(path, body, "POST", key)
        assert api(path, body, "POST", key)["id"] == result["id"]
        assert api(path, body, "POST", uuid4().hex)["id"] == result["id"]
        saved = api(path + "/" + result["id"])
        assert saved["document"] == result["document"]
        document = saved["document"]
        assert verify_content_hash(EvidencePack.model_validate(document["pack"]))
        assert verify_content_hash(ResearchBrief.model_validate(document["brief"]))
        assert document["quote_checks"] and all(
            item["matched"] for item in document["quote_checks"]
        )
        assert not document["planning_ready"] and not document["brief"]["findings"]
        assert (
            len(document["pack"]["items"]) == 1
            and document["pack"]["items"][0]["kind"] == "dataset"
        )
        audit = api(f"/v1/projects/{identity}/llm")
        assert len(audit["calls"]) == 1 and not audit["provider_calls_enabled"]
        if args.local_model:
            from menumotion_api.evidence.loopback import create_local_preview
            from menumotion_api.profile import LOCAL_USER_ID

            from scripts.build_local_evidence import local_store

            selected_media = [UUID(media_job["job_id"])] if args.include_page_image else []
            semantic = create_local_preview(
                UUID(identity),
                UUID(body["intake_id"]),
                LOCAL_USER_ID,
                local_store(),
                args.local_model,
                selected_media,
            )
            replay = create_local_preview(
                UUID(identity),
                UUID(body["intake_id"]),
                LOCAL_USER_ID,
                local_store(),
                args.local_model,
                selected_media,
            )
            assert replay["id"] == semantic["id"]
            semantic_doc = semantic["document"]
            assert (
                semantic_doc["mode"] == "local_semantic_preview"
                and not semantic_doc["planning_ready"]
            )
            assert semantic_doc["quote_checks"] and all(
                c["matched"] for c in semantic_doc["quote_checks"]
            )
            assert semantic_doc["inference"]["selected_media"] == [] or args.include_page_image
            audit = api(f"/v1/projects/{identity}/llm")
            assert (
                audit["local_inference_observed"] and not audit["external_provider_calls_enabled"]
            )
            assert audit["budget"]["spent_microusd"] == audit["budget"]["held_microusd"] == 0
            report.update(
                provider_calls=True,
                local_inference=True,
                model=args.local_model,
                selected_page_image=args.include_page_image,
                model_digest=semantic_doc["inference"]["model_digest"],
                model_quote_checks=len(semantic_doc["quote_checks"]),
                semantic_preview_replayed=True,
                external_provider_calls=False,
            )
        report.update(
            status="passed",
            checks=[
                "real-parsed-page-quotes",
                "frozen-intake-gate",
                "immutable-source-backed-dataset",
                "stable-preview-replay",
                "shared-contract-hashes",
                "unresolved-scientific-interpretation",
                "private-persisted-page-image",
                "media-job-replay",
            ],
            planning_ready=False,
        )
    finally:
        for job in api(f"/v1/projects/{identity}/jobs"):
            if job["status"] in {"queued", "leased"}:
                api(f"/v1/projects/{identity}/jobs/{job['id']}/cancel", {}, "POST")
        deadline = time.monotonic() + 40
        while True:
            try:
                api(f"/v1/projects/{identity}", method="DELETE")
                break
            except HTTPError as error:
                if error.code != 409 or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        report["synthetic_project_removed"] = True
        output = Path(".cache/evidence/live-http.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
