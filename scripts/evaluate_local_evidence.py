"""Evaluate installed-local-model extraction without exposing the oracle to inference."""

import argparse
import json
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

from menumotion_agent.local_model import LocalModel
from menumotion_api.evidence.local import extract_local
from menumotion_api.evidence.rules import build

from scripts.check_evidence_fixture import fixture_sources
from scripts.evaluate_fixture import normalized


def report(run: int, item: dict[str, Any]) -> None:
    print(json.dumps({"run": run, **item}), flush=True)


def score_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Open the withheld reference only after generation; preserve exact scorer semantics."""
    oracle = json.loads(Path("evals/fixtures/janus-feedback/truth/claims.json").read_text())
    claims = [item for item in bundle["pack"]["items"] if item["kind"] == "claim"]
    found, extras = [], []
    for item in claims:
        match = next(
            (
                entry
                for entry in oracle
                if entry["page"] == item["source"]["page"]
                and normalized(entry["quote"]) == normalized(item["source"]["quote"])
            ),
            None,
        )
        if match:
            found.append(match["id"])
        else:
            extras.append(item["id"])
    matched = sum(check["matched"] for check in bundle["quote_checks"])
    return {
        "claims": len(claims),
        "matched_oracle_ids": sorted(set(found)),
        "claim_recall": len(set(found)) / len(oracle),
        "quote_match_ratio": matched / len(bundle["quote_checks"])
        if bundle["quote_checks"]
        else 0.0,
        "unmatched_quotes": len(bundle["quote_checks"]) - matched,
        "extra_quote_verified_claim_ids": extras,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="qwen3:4b-instruct")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--pages", type=int, default=100)
    parser.add_argument("--context-tokens", type=int, choices=[8192, 16384], default=8192)
    args = parser.parse_args()
    if not 1 <= args.runs <= 3 or not 1 <= args.pages <= 100:
        raise ValueError("Use one to three runs and one to 100 pages")
    sources, intake = fixture_sources()
    model = replace(LocalModel.installed(args.model), context_tokens=args.context_tokens)
    for source in sources:
        if source["role"] == "manuscript":
            source["report"] = {
                **source["report"],
                "pages": min(source["report"]["pages"], args.pages),
            }
    root = Path(".cache/evidence/local") / model.digest[:12] / str(uuid4())
    root.mkdir(parents=True, exist_ok=True)
    results = []
    for number in range(1, args.runs + 1):
        proposal, usage = extract_local(
            sources,
            model,
            seed=42,
            progress=partial(report, number),
            cache_directory=root / f"run-{number}-pages",
        )
        bundle = build(sources, proposal, mode="local_semantic_preview")
        (root / f"run-{number}-proposal.json").write_text(proposal.model_dump_json(indent=2) + "\n")
        (root / f"run-{number}-bundle.json").write_text(json.dumps(bundle, indent=2) + "\n")
        # Evaluation begins only after generation and source verification finish.
        oracle = json.loads(Path("evals/fixtures/janus-feedback/truth/claims.json").read_text())
        claims = [item for item in bundle["pack"]["items"] if item["kind"] == "claim"]
        found = []
        extras = []
        for item in claims:
            match = next(
                (
                    entry
                    for entry in oracle
                    if entry["page"] == item["source"]["page"]
                    and normalized(entry["quote"]) == normalized(item["source"]["quote"])
                ),
                None,
            )
            if match:
                found.append(match["id"])
            else:
                extras.append(item["id"])
        matched = sum(check["matched"] for check in bundle["quote_checks"])
        ratio = matched / len(bundle["quote_checks"]) if bundle["quote_checks"] else 0.0
        result = {
            "run": number,
            "model": model.name,
            "digest": model.digest,
            "claims": len(claims),
            "matched_oracle_ids": sorted(set(found)),
            "claim_recall": len(set(found)) / len(oracle),
            "quote_match_ratio": ratio,
            "unmatched_quotes": len(bundle["quote_checks"]) - matched,
            "extra_quote_verified_claim_ids": extras,
            "input_tokens": sum(item["input_tokens"] for item in usage),
            "output_tokens": sum(item["output_tokens"] for item in usage),
            "seconds": sum(item["seconds"] for item in usage),
            "intake_ready": intake["ready"],
            "reused_responses": sum(item["reused_response"] for item in usage),
        }
        results.append(result)
        print(json.dumps({"RESULT": result}), flush=True)
        (root / "summary.json").write_text(
            json.dumps(
                {
                    "runs": results,
                    "acceptance_passed": len(results) == 3
                    and all(
                        item["claim_recall"] >= 0.9
                        and item["quote_match_ratio"] >= 0.95
                        and item["reused_responses"] == 0
                        for item in results
                    ),
                    "local_inference": True,
                    "paid_api_calls": False,
                },
                indent=2,
            )
            + "\n"
        )
    print(json.dumps({"results_directory": str(root)}), flush=True)


if __name__ == "__main__":
    main()
