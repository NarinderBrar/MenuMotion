"""Actual T0 ingest → confirmed intake → three fresh audited local evidence drafts."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from functools import partial
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from menumotion_api.evidence.api import frozen_inputs
from menumotion_api.evidence.loopback import create_local_preview
from menumotion_api.evidence.rules import Candidate, Proposal, build
from menumotion_api.profile import LOCAL_USER_ID

from scripts.build_local_evidence import local_store
from scripts.check_local_parsing import api
from scripts.evaluate_local_evidence import report, score_bundle


def corrections_for(files: list[dict[str, Any]], record: dict[str, Any]) -> dict[str, Any]:
    if record.get("confirmed") is not True or record.get("scope") != "synthetic_T0_intake":
        raise ValueError("This fixture requires confirmed owner metadata")
    indexed = {item["path"]: item for item in files}
    if set(record["sources"]) - indexed.keys():
        raise ValueError("Confirmed corrections name an unavailable source")
    result = {}
    for path, entry in record["sources"].items():
        source = indexed[path]
        if source["sha256"] != entry["sha256"]:
            raise ValueError("Confirmed correction hash differs from the accepted source")
        result[source["source_id"]] = entry["correction"]
    return {"sources": result}


def run_worker(project: str, pool: str) -> None:
    token = api("/v1/worker-sessions", {"pool": pool, "project_id": project}, "POST")["token"]
    process = subprocess.run(
        [sys.executable, "-m", "menumotion_agent.main", "--once"],
        capture_output=True,
        timeout=280,
        env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "MENUMOTION_WORKER_TOKEN": token},
    )
    if process.returncode:
        raise RuntimeError(process.stderr.decode()[-2000:])


def remove_project(identity: str) -> None:
    for job in api(f"/v1/projects/{identity}/jobs"):
        if job["status"] in {"queued", "leased"}:
            api(f"/v1/projects/{identity}/jobs/{job['id']}/cancel", {}, "POST")
    deadline = time.monotonic() + 40
    while True:
        try:
            api(f"/v1/projects/{identity}", method="DELETE")
            return
        except HTTPError as error:
            if error.code != 409 or time.monotonic() > deadline:
                raise
            time.sleep(0.2)


def controls(sources: list[dict[str, Any]]) -> dict[str, bool]:
    source = next(item for item in sources if item["role"] == "manuscript")
    quote = "This invented assertion must never become accepted scientific evidence."
    results = {}
    for name, identity, page in [
        ("invented_quote", source["source_id"], 1),
        ("foreign_source", str(uuid4()), 1),
        ("unavailable_page", source["source_id"], 100),
    ]:
        proposal = Proposal(
            candidates=[
                Candidate(
                    source_id=UUID(identity),
                    page=page,
                    quote=quote,
                    statement=quote,
                    evidence_label="model_output",
                )
            ]
        )
        result = build(sources, proposal, mode="local_semantic_preview", intake_ready=True)
        results[name] = not result["quote_checks"][0]["matched"] and any(
            issue["code"] == "unmatched_quote" for issue in result["pack"]["unresolved"]
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, choices=[1, 2, 3], default=3)
    parser.add_argument("--model", default="qwen3:4b-instruct")
    parser.add_argument("--keep-project", action="store_true")
    args = parser.parse_args()
    record = json.loads(Path("evals/evidence/local-inference/T0-intake.json").read_text())
    content = Path("evals/fixtures/janus-feedback/janus-feedback-upload.zip").read_bytes()
    if record["archive_sha256"] != "sha256:" + hashlib.sha256(content).hexdigest():
        raise ValueError("Confirmed fixture archive changed")
    root = Path(".cache/evidence/acceptance") / uuid4().hex
    root.mkdir(parents=True)
    project = api(
        "/v1/synthetic-projects", {"title": "Synthetic T0 evidence acceptance"}, "POST", uuid4().hex
    )
    identity = project["id"]
    print(json.dumps({"project_id": identity, "results_directory": str(root)}), flush=True)
    summary: dict[str, Any] = {
        "acceptance_passed": False,
        "project_id": identity,
        "external_provider_calls": False,
        "approved": False,
        "runs": [],
    }
    try:
        ticket = api(
            f"/v1/projects/{identity}/uploads",
            {
                "filename": "synthetic-T0.zip",
                "sha256": record["archive_sha256"],
                "size_bytes": len(content),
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
            run_worker(identity, pool)
        path = f"/v1/projects/{identity}/intake"
        intake = api(path)
        assert intake["status"] == "needs_input"
        intake = api(
            path,
            {
                "revision": intake["revision"],
                "corrections": corrections_for(intake["report"]["files"], record),
            },
            "PATCH",
        )
        assert intake["status"] == "needs_input" and intake["report"]["ready"]
        # The author starts round 1; planning never starts by itself.
        intake = api(path + "/start", {"revision": intake["revision"]}, "POST")
        assert intake["status"] == "frozen" and intake["report"]["ready"]
        intake_id = UUID(intake["planning_request"]["intake_id"])
        (root / "frozen-intake.json").write_text(json.dumps(intake, indent=2) + "\n")
        store = local_store()
        with store.connection() as read_conn:
            _, sources = frozen_inputs(read_conn, store, UUID(identity), LOCAL_USER_ID, intake_id)
        negative = controls(sources)
        all_requests: set[str] = set()
        wire_inputs = []
        for number in range(1, args.runs + 1):
            result = create_local_preview(
                UUID(identity),
                intake_id,
                LOCAL_USER_ID,
                store,
                args.model,
                evaluation_run_id=uuid4().hex,
                progress=partial(report, number),
            )
            bundle = result["document"]
            checked = score_bundle(bundle)  # The key is first read AFTER model generation.
            request_ids = bundle["inference"]["request_ids"]
            assert not all_requests.intersection(request_ids)
            all_requests.update(request_ids)
            with store.connection() as raw_conn:
                conn: Any = raw_conn
                calls = conn.execute(
                    "SELECT c.*,r.status AS request_status FROM llm_calls c "
                    "JOIN llm_requests r ON r.project_id=c.project_id AND r.id=c.request_id "
                    "WHERE c.project_id=%s AND c.request_id=ANY(%s)",
                    (UUID(identity), [UUID(value) for value in request_ids]),
                ).fetchall()
            assert len(calls) == len(request_ids)
            assert all(
                call["provider"] == "ollama_loopback"
                and call["status"] == "succeeded"
                and call["request_status"] == "succeeded"
                and call["usage_confirmed"]
                and call["reserved_microusd"] == call["cost_microusd"] == 0
                for call in calls
            )
            wires = [entry["wire_input_hash"] for entry in bundle["inference"]["diagnostics"]]
            wire_inputs.append(wires)
            outcome = {
                "run": number,
                **checked,
                "pack_id": str(result["id"]),
                "planning_ready": bundle["planning_ready"],
                "approved": bundle["approved"],
                "fresh_audited_calls": len(calls),
                "request_ids": request_ids,
                "model_digest": bundle["inference"]["model_digest"],
                "negative_controls": negative,
                "input_tokens": sum(call["tokens_in"] for call in calls),
                "output_tokens": sum(call["tokens_out"] for call in calls),
            }
            (root / f"run-{number}.json").write_text(json.dumps(bundle, indent=2) + "\n")
            summary["runs"].append(outcome)
            summary["wire_inputs_identical"] = all(value == wire_inputs[0] for value in wire_inputs)
            summary["acceptance_passed"] = (
                len(summary["runs"]) == 3
                and summary["wire_inputs_identical"]
                and all(
                    row["claim_recall"] >= 0.9
                    and row["quote_match_ratio"] >= 0.95
                    and row["planning_ready"]
                    and all(row["negative_controls"].values())
                    for row in summary["runs"]
                )
            )
            (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
            print(
                json.dumps(
                    {
                        "RESULT": {
                            key: value
                            for key, value in outcome.items()
                            if key not in {"request_ids", "extra_quote_verified_claim_ids"}
                        }
                    }
                ),
                flush=True,
            )
    finally:
        if not args.keep_project or not summary["acceptance_passed"]:
            remove_project(identity)
            summary["synthetic_project_removed"] = True
        else:
            summary["synthetic_project_retained_for_review"] = True
        (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    if not summary["acceptance_passed"]:
        raise RuntimeError("T0 three-run evidence acceptance gate did not pass")
    print(
        json.dumps(
            {"acceptance_passed": True, "results_directory": str(root), "project_id": identity}
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
