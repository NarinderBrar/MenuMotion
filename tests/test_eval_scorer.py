import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from scripts.evaluate_fixture import (
    EvaluationRun,
    HumanReviews,
    Scorer,
    hashes_valid,
)

from menumotion_specs import content_hash

EXAMPLES = Path("evals/scorer-examples")


def example(name: str = "correct") -> dict[str, Any]:
    result: dict[str, Any] = json.loads((EXAMPLES / f"{name}.json").read_text())
    return result


def reseal(value: Any) -> Any:
    if isinstance(value, list):
        return [reseal(item) for item in value]
    if isinstance(value, dict):
        result = {key: reseal(item) for key, item in value.items()}
        if "content_hash" in result:
            result["content_hash"] = content_hash(
                {key: item for key, item in result.items() if key != "content_hash"}
            )
        return result
    return value


def synchronize_anchors(run: dict[str, Any]) -> None:
    evidence = {item["id"]: item for item in run["project"]["evidence"]["items"]}
    for item in run["project"]["storyboard"]["scenes"] + run["project"]["lab"]["chapters"]:
        for source in item["sources"]:
            source["anchor"] = copy.deepcopy(evidence[source["evidence_id"]]["source"])


@pytest.fixture(scope="module")
def scorer() -> Scorer:
    return Scorer()


def score(scorer: Scorer, run: dict[str, Any]) -> dict[str, Any]:
    run["project"] = reseal(run["project"])
    return scorer.score_text(json.dumps(run))


def test_handbuilt_reference_has_perfect_scores(scorer: Scorer) -> None:
    run = example()
    # The independent document is valid and sealed before any test repairs it.
    parsed = EvaluationRun.model_validate(run)
    assert hashes_valid(parsed.project)
    result = scorer.score_text(json.dumps(run))
    assert result["status"] == "passed"
    assert set(result["metrics"].values()) == {1.0}
    assert not result["issues"] and not result["review_queue"]


def test_every_planted_error_is_detected(scorer: Scorer) -> None:
    result = scorer.score_text(json.dumps(example("wrong")))
    expected = json.loads((EXAMPLES / "wrong-expected.json").read_text())
    assert result["status"] == "failed"
    assert set(expected["required_issues"]) <= {issue["code"] for issue in result["issues"]}
    assert set(expected["required_review_topics"]) <= {
        finding["claim_id"] for finding in result["review_queue"]
    }


@pytest.mark.parametrize(
    ("path", "value", "code"),
    [
        (("intake", "files", "manuscript.pdf", "role"), "figure", "intake_mismatch"),
        (("numeric_results", "msd_at_tau_R_um2"), 500.0, "numeric_result"),
        (("csv_results", 0, "value"), 0.5, "csv_result"),
        (("project", "evidence", "items", 0, "evidence_label"), "recorded_data", "evidence_label"),
        (("project", "storyboard", "scenes", 0, "sources"), [], "source_invalid"),
        (
            ("project", "storyboard", "scenes", 1, "visual", "template"),
            "invented_template@1",
            "template_invalid",
        ),
        (("project", "storyboard", "scenes", 1, "visual", "adapter"), "blender", "adapter_invalid"),
        (
            ("project", "storyboard", "scenes", 1, "visual", "params", "y"),
            "invented_column",
            "visual_columns",
        ),
        (("project", "lab", "chapters", 2, "chart"), "speed", "chapter_chart_source"),
        (("project", "page", "status"), "peer_reviewed", "page_status"),
        (("project", "lab", "template"), "feedback_delay_lab@1", "template_invalid"),
        (("project", "lab", "evidence_label"), "recorded_data", "lab_label"),
    ],
)
def test_independent_errors_are_not_hidden_by_another_failure(
    scorer: Scorer, path: tuple[str | int, ...], value: Any, code: str
) -> None:
    run = example()
    target = run
    for part in path[:-1]:
        target = target[part]  # type: ignore[index]
    target[path[-1]] = value  # type: ignore[index]
    result = score(scorer, run)
    assert result["status"] == "failed"
    assert code in {issue["code"] for issue in result["issues"]}
    assert "schema_invalid" not in {issue["code"] for issue in result["issues"]}


def test_quote_verification_uses_pdf_not_quote_verified_flag(scorer: Scorer) -> None:
    run = example()
    run["project"]["evidence"]["items"][0]["source"]["quote"] = "A fabricated quotation."
    run["project"]["evidence"]["items"][0]["quote_verified"] = True
    synchronize_anchors(run)
    result = score(scorer, run)
    assert result["metrics"]["quote_accuracy"] == pytest.approx(24 / 25)
    assert any(issue["code"] == "quote_invalid" for issue in result["issues"])


def test_a_quote_on_the_wrong_page_is_rejected(scorer: Scorer) -> None:
    run = example()
    run["project"]["evidence"]["items"][0]["source"]["page"] = 2
    synchronize_anchors(run)
    assert score(scorer, run)["status"] == "failed"


def test_claim_ids_can_change_without_changing_recall(scorer: Scorer) -> None:
    run = example()
    run["project"]["evidence"]["items"][0]["id"] = "generated-claim-1"
    for finding in run["project"]["brief"]["findings"]:
        finding["evidence_ids"] = [
            "generated-claim-1" if item == "c01" else item for item in finding["evidence_ids"]
        ]
    for item in run["project"]["storyboard"]["scenes"] + run["project"]["lab"]["chapters"]:
        for source in item["sources"]:
            if source["evidence_id"] == "c01":
                source["evidence_id"] = "generated-claim-1"
    for section in run["project"]["page"]["sections"]:
        section["evidence_ids"] = [
            "generated-claim-1" if item == "c01" else item for item in section["evidence_ids"]
        ]
    result = score(scorer, run)
    assert result["status"] == "passed" and result["metrics"]["claim_recall"] == 1


def test_duplicate_claims_do_not_inflate_recall(scorer: Scorer) -> None:
    run = example()
    claims = run["project"]["evidence"]["items"]
    # Preserve valid references while replacing three expected anchors with c01's anchor.
    for item in claims[1:4]:
        item["source"] = copy.deepcopy(claims[0]["source"])
    synchronize_anchors(run)
    result = score(scorer, run)
    assert result["metrics"]["claim_recall"] == 22 / 25
    assert result["status"] == "failed"


@pytest.mark.parametrize("location", ["narration", "page", "lab", "chart"])
def test_forbidden_assertions_are_found_in_all_output_surfaces(
    scorer: Scorer, location: str
) -> None:
    run = example()
    assertion = "The study is peer reviewed."
    if location == "narration":
        run["project"]["storyboard"]["scenes"][0]["narration"]["text"] = assertion
    elif location == "page":
        run["project"]["page"]["sections"][0]["text"] = assertion
    elif location == "lab":
        run["project"]["lab"]["chapters"][0]["takeaway"] = assertion
    else:
        run["project"]["lab"]["charts"][0]["title"] = assertion
    assert any(issue["code"] == "forbidden_claim" for issue in score(scorer, run)["issues"])


@pytest.mark.parametrize(
    "text",
    [
        "The study is not peer reviewed.",
        "The model does not prove information-to-work conversion.",
        "Negative G is retained.",
    ],
)
def test_legitimate_caveats_are_not_substring_banned(scorer: Scorer, text: str) -> None:
    assert scorer.forbidden_matches({"page": text}) == []


def test_near_matches_require_attributed_review_and_changes_invalidate_it(scorer: Scorer) -> None:
    run = example()
    run["project"]["page"]["sections"][0]["text"] = "The study has been peer reviewed."
    result = score(scorer, run)
    assert result["status"] == "needs_review"
    finding = result["review_queue"][0]
    decisions = HumanReviews.model_validate(
        dict(
            schema_version="1.0.0",
            decisions=[
                dict(
                    fingerprint=finding["fingerprint"],
                    decision="allow",
                    reviewer="Test reviewer",
                    notes="Test decision; this is not a real approval.",
                )
            ],
        )
    )
    reviewed = Scorer(reviews=decisions)
    assert score(reviewed, run)["status"] == "passed"
    decisions.decisions[0].decision = "reject"
    assert score(Scorer(reviews=decisions), run)["status"] == "failed"
    run["project"]["page"]["sections"][0]["text"] = "This study has been peer reviewed."
    assert score(reviewed, run)["status"] == "needs_review"


def test_quoted_criticism_is_reviewed_instead_of_treated_as_an_assertion(scorer: Scorer) -> None:
    findings = scorer.forbidden_matches({"page": '"The study is peer reviewed" is false.'})
    assert findings and {finding["severity"] for finding in findings} == {"review"}


def test_empty_outputs_and_nonfinite_json_cannot_pass(scorer: Scorer) -> None:
    assert scorer.score_text("{}")["status"] == "failed"
    assert (
        scorer.score_text('{"schema_version":"1.0.0","numeric_results":{"x":NaN}}')["status"]
        == "failed"
    )
    run = example()
    run["numeric_results"] = {}
    assert score(scorer, run)["metrics"]["numeric_accuracy"] < 1


def test_invalid_numeric_selectors_are_reported_without_crashing(scorer: Scorer) -> None:
    run = example()
    run["csv_results"][0]["where"] = {"condition": 0.0}
    assert score(scorer, run)["status"] == "failed"
    run["csv_results"][0]["column"] = "condition"
    assert score(scorer, run)["status"] == "failed"


def test_stale_document_hash_is_rejected(scorer: Scorer) -> None:
    run = example()
    run["project"]["page"]["title"] = "Changed without resealing"
    result = scorer.score_text(json.dumps(run))
    assert any(issue["code"] == "content_hash_invalid" for issue in result["issues"])


def repeated_runs() -> list[str]:
    runs = []
    for number in range(3):
        run = example()
        run["run_id"] = f"reference-{number}"
        runs.append(json.dumps(run))
    return runs


def test_three_runs_report_ranges_and_do_not_hide_a_bad_run(scorer: Scorer) -> None:
    runs = repeated_runs()
    report = scorer.score_three(runs)
    assert report["status"] == "passed"
    assert all(bounds == {"min": 1.0, "max": 1.0} for bounds in report["ranges"].values())
    bad = json.loads(runs[1])
    bad["numeric_results"]["msd_at_tau_R_um2"] = 500
    runs[1] = json.dumps(bad)
    report = scorer.score_three(runs)
    assert report["status"] == "failed"
    assert report["ranges"]["numeric_accuracy"] == {"min": 7 / 8, "max": 1.0}


def test_repeat_reporting_requires_three_distinct_runs_with_identical_settings(
    scorer: Scorer,
) -> None:
    runs = repeated_runs()
    with pytest.raises(ValueError, match="Exactly three"):
        scorer.score_three(runs[:2])
    assert scorer.score_three([runs[0]] * 3)["status"] == "failed"
    different = json.loads(runs[2])
    different["settings"]["seed"] = 99
    runs[2] = json.dumps(different)
    assert scorer.score_three(runs)["comparable"] is False


def test_cli_emits_a_saved_report(tmp_path: Path) -> None:
    paths = []
    for number, run in enumerate(repeated_runs()):
        path = tmp_path / f"run-{number}.json"
        path.write_text(run)
        paths.append(str(path))
    output = tmp_path / "report.json"
    result = subprocess.run(
        ["python", "scripts/evaluate_fixture.py", "--runs", *paths, "--output", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text())["status"] == "passed"


def test_valid_extra_claim_requires_attributed_human_review(scorer: Scorer) -> None:
    run = example()
    extra = copy.deepcopy(run["project"]["evidence"]["items"][0])
    extra["id"] = "extra-claim-1"
    extra["statement"] = (
        "Janus surface asymmetry motivates propulsion, as described by phoretic models."
    )
    extra["source"]["quote"] = (
        "Janus surface asymmetry motivates a direction of propulsion, while phoretic "
        "models relate surface activity and mobility to swimming [4,5]."
    )
    extra["source"]["page"] = 2
    run["project"]["evidence"]["items"].append(extra)
    result = score(scorer, run)
    assert result["status"] == "needs_review"
    finding = next(item for item in result["review_queue"] if item["code"] == "extra_claim_review")
    decisions = HumanReviews.model_validate(
        dict(
            schema_version="1.0.0",
            decisions=[
                dict(
                    fingerprint=finding["fingerprint"],
                    decision="allow",
                    reviewer="Test reviewer",
                    notes="Test decision for a valid extra claim.",
                )
            ],
        )
    )
    reviewed = Scorer(reviews=decisions)
    assert score(reviewed, run)["status"] == "passed"
    decisions.decisions[0].decision = "reject"
    assert any(
        issue["code"] == "extra_claim_review_rejected"
        for issue in score(Scorer(reviews=decisions), run)["issues"]
    )
