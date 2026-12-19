# Offline evaluation scorer (Task 1.4)

This directory holds **hand-built, curated** scorer self-test artifacts. They are **not AI outputs** and **not real Janus T0 runs**.

## Files

- `correct.json` — curated full `ProjectSpec` export that should score 100% against the approved Janus fixture answer key.
- `wrong.json` — a valid, resealed contract containing planted independent errors.
- `wrong-expected.json` — required error codes and near-match review topics the scorer must detect in `wrong.json`.

## Scorer

`scripts/evaluate_fixture.py` compares **three** evaluation run exports against the approved, withheld Janus answer key in `evals/fixtures/janus-feedback/`.

```bash
UV_CACHE_DIR=.cache/uv PYTHONPATH= PYTHONNOUSERSITE=1 \
  uv run --locked --all-packages python scripts/evaluate_fixture.py \
  --runs run1.json run2.json run3.json --output report.json
# optional trusted evaluator decisions:
#   --reviews reviews.json
```

Exit codes: `0` passed, `1` failed, `2` needs human review.

`make scorer-check` runs `scripts/check_eval_scorer.py`, which builds three **distinct hand-built reference run IDs** from `correct.json`, requires every metric to be 100% with zero ranges, and requires every planted error/near-match in `wrong.json`.

## Run envelope

Each run JSON validates as `EvaluationRun` (schema `1.0.0`) with strict/extra-forbidden contracts and duplicate-key/nonfinite-number rejection:

- `run_id` — distinct per run; three runs are required.
- `settings` — run settings; all three runs must be identical for comparable ranges.
- `intake` — intake/profile output to compare with `truth/expected_intake.json`.
- `project` — full `ProjectSpec` (`menumotion_specs.models.ProjectSpec`), including evidence, storyboard, lab, page and brief.
- `numeric_results` — `dict[str, float]` for selected reference values named by the answer key.
- `csv_results` — list of `{file, column, where, value}` samples. Values are recomputed from trusted fixture CSVs (never from submitted file paths).

## Metrics and thresholds

| Metric                | Threshold | Meaning                                                                                                                   |
| --------------------- | --------: | ------------------------------------------------------------------------------------------------------------------------- |
| `intake_accuracy`     |      1.00 | Intake fields match expected intake (warning prose/categorical order ignored; warning codes and meaning preserved).       |
| `claim_recall`        |    ≥ 0.90 | Approved key claims found by exact normalized source quote/page anchor.                                                   |
| `quote_accuracy`      |    ≥ 0.95 | Claim/dataset anchors are valid. Claim quotes are checked against actual PDF pages via `pdftotext`, not `quote_verified`. |
| `label_accuracy`      |      1.00 | Evidence/storyboard/lab labels match allowed labels.                                                                      |
| `source_accuracy`     |      1.00 | Scene/lab sources resolve to valid anchors and allowed topic sources.                                                     |
| `template_accuracy`   |      1.00 | Templates/adapters/allowed combinations match storyboard expectations.                                                    |
| `storyboard_coverage` |      1.00 | Required video topics and lab chapters are covered.                                                                       |
| `numeric_accuracy`    |      1.00 | Expected numeric references and all expected CSV G samples match.                                                         |

Explicit errors also block passing (schema/hash failures, intake mismatches, invalid quotes, missing required claims, invalid sources/templates/labels, numeric/CSV errors, forbidden assertions, rejected human reviews).

## Forbidden claims and human review

The scorer scans evidence statements, narration, overlays, page text, brief, lab chapters/assumptions/chart titles and control labels.

- Exact/clearly contextualized forbidden assertions are errors.
- Fuzzy or quoted-criticism wording is queued for human review.
- Approved truth-quote sentences and explicit legitimate caveats are allowlisted.

`--reviews` accepts a trusted **evaluator-authored** `HumanReviews` document (never candidate-supplied):

```json
{
  "schema_version": "1.0.0",
  "decisions": [
    {
      "fingerprint": "<sha256 from finding>",
      "decision": "allow|reject",
      "reviewer": "Name",
      "notes": "Reason"
    }
  ]
}
```

Fingerprints bind the finding location and exact finding text (and for valid extra claims, statement/label/source details). Edits invalidate prior decisions.

Valid claims with PDF-verified anchors that are absent from the 25-claim key are queued as `extra_claim_review` (not hard failures), because the key does not enumerate every possible true manuscript statement. Invalid quotes remain errors.

## Limitations

- Heuristic/oracle matching does not prove semantic equivalence of arbitrary paraphrases.
- Near matches require human review; unknown paraphrases can be missed.
- Scores cover **T0 export structure/content checks only**. They do not prove render quality, runtime safety, variant behavior, or AI benchmark quality.
- `make scorer-check` is a **hand-built self-test** of the scorer, not evidence from real model runs.
