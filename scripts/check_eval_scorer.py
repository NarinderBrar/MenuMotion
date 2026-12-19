"""Validate the offline scorer on curated artifacts; never call an AI provider."""

import json
from pathlib import Path
from typing import Any

from scripts.evaluate_fixture import REPO, Scorer


def check(output: Path = REPO / ".cache/evals/scorer") -> None:
    examples = REPO / "evals/scorer-examples"
    correct: dict[str, Any] = json.loads((examples / "correct.json").read_text())
    runs = []
    output.mkdir(parents=True, exist_ok=True)
    for index in range(3):
        run = dict(correct, run_id=f"handbuilt-reference-{index + 1}")
        text = json.dumps(run, indent=2, ensure_ascii=False) + "\n"
        runs.append(text)
        (output / f"run-{index + 1}.json").write_text(text)
    scorer = Scorer()
    report = scorer.score_three(runs)
    if report["status"] != "passed" or any(
        bounds != {"min": 1.0, "max": 1.0} for bounds in report["ranges"].values()
    ):
        raise ValueError(f"Correct reference failed: {report}")
    wrong = scorer.score_text((examples / "wrong.json").read_text())
    expected = json.loads((examples / "wrong-expected.json").read_text())
    errors = {issue["code"] for issue in wrong["issues"]}
    pending = {finding["claim_id"] for finding in wrong["review_queue"]}
    if wrong["status"] != "failed" or not set(expected["required_issues"]) <= errors:
        raise ValueError(f"Planted errors were missed: {wrong}")
    if not set(expected["required_review_topics"]) <= pending:
        raise ValueError("Planted near match was not queued for review")
    (output / "reference-report.json").write_text(json.dumps(report, indent=2) + "\n")
    (output / "wrong-report.json").write_text(json.dumps(wrong, indent=2) + "\n")
    print(f"Scorer validated: eight metrics at 100%, all planted errors caught. Reports: {output}")


if __name__ == "__main__":
    check()
