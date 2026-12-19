"""Three T0 extractive previews; report unmet scientific acceptance without using truth as input."""

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

from menumotion_api.evidence.rules import (
    Candidate,
    Proposal,
    build,
    context_for,
    extractive_proposal,
)
from menumotion_api.intake_rules import Corrections, evaluate
from menumotion_api.llm.types import canonical


def fixture_sources() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    evidence = Path(".cache/evidence/fixture")
    evidence.mkdir(parents=True, exist_ok=True)
    cached = Path(".cache/parsing/T0.json")
    if not cached.exists():
        subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.check_parsing",
                "--cases",
                "T0",
                "--evidence-dir",
                str(evidence),
            ],
            check=True,
        )
        cached = evidence / "T0.json"
    parsed = json.loads(cached.read_text())["report"]
    runtime = json.loads(Path("infra/parsing/runtime.json").read_text())["runtime_version"]
    assert parsed["runtime_version"] == runtime, "Regenerate parser evidence after runtime changes"
    inputs = []
    with zipfile.ZipFile("evals/fixtures/janus-feedback/janus-feedback-upload.zip") as archive:
        assert set(archive.namelist()) == {item["path"] for item in parsed["profiles"]}
        for item in parsed["profiles"]:
            assert (
                item["sha256"] == "sha256:" + hashlib.sha256(archive.read(item["path"])).hexdigest()
            )
            mime = {
                ".pdf": "application/pdf",
                ".csv": "text/csv",
                ".md": "text/markdown",
                ".png": "image/png",
            }[Path(item["path"]).suffix]
            inputs.append({**item, "profile_id": "audit:" + item["source_id"], "mime": mime})
    intake = evaluate(inputs, Corrections(), {})
    assert not intake["ready"], "This audit must not bypass the still-open T0 intake gate"
    reports = {item["source_id"]: item["report"] for item in inputs}
    sources = [{**item, "report": reports[item["source_id"]]} for item in intake["files"]]
    return sources, intake


def main() -> None:
    sources, intake = fixture_sources()
    evidence = Path(".cache/evidence/fixture")
    evidence.mkdir(parents=True, exist_ok=True)
    runs = []
    hashes = []
    for number in range(3):
        context = context_for(sources)
        proposal = extractive_proposal(context)
        result = build(sources, proposal)
        assert result["quote_checks"] and all(check["matched"] for check in result["quote_checks"])
        assert not result["planning_ready"] and not result["brief"]["findings"]
        assert not any(item["kind"] == "claim" for item in result["pack"]["items"])
        bad = Candidate(
            source_id=proposal.candidates[0].source_id,
            page=1,
            quote="This invented quotation cannot be in the manuscript.",
            statement="This invented quotation cannot be in the manuscript.",
        )
        planted = build(sources, Proposal(candidates=[bad]))
        assert not planted["quote_checks"][0]["matched"]
        assert "unmatched_quote" in {issue["code"] for issue in planted["pack"]["unresolved"]}
        (evidence / f"run-{number + 1}.json").write_text(json.dumps(result, indent=2) + "\n")
        hashes.append(hashlib.sha256(canonical(result)).hexdigest())
        runs.append(
            {
                "matched_candidate_quotes": len(result["quote_checks"]),
                "accepted_claims": 0,
                "accepted_datasets": sum(
                    item["kind"] == "dataset" for item in result["pack"]["items"]
                ),
                "unmatched_quote_control_flagged": True,
            }
        )
    assert len(set(hashes)) == 1
    # The oracle is consulted only after generation, solely as the recall denominator.
    expected = len(json.loads(Path("evals/fixtures/janus-feedback/truth/claims.json").read_text()))
    summary: dict[str, Any] = {
        "checks_passed": True,
        "acceptance_passed": False,
        "mode": "extractive_preview",
        "runs": runs,
        "repeat_hashes": hashes,
        "expected_claims": expected,
        "claim_recall": 0.0,
        "accepted_claim_quote_accuracy": None,
        "intake_ready": False,
        "candidate_quote_match_ratio": 1.0,
        "provider_calls": False,
    }
    (evidence / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
