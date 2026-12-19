# Janus feedback answer key

This approved answer key is withheld from uploads. `claims.json` preserves c01–c04 and expands to
25 claims with exact PDF page anchors. All numeric findings are synthetic model
outputs. `illustration` is the presentation label for contextual statements and
caveats; it never makes them observations. Figure roles are in expected intake.
Review covers these label choices as well as the science.

`expected_intake.json` records all 20 input roles, SHA-256 hashes, seven CSV
profiles, units, observed bounds and warnings. Profiles are snapshots of these
inputs, not scientific parameter validity ranges. IDs are categorical, even if
numeric in CSV storage. Unit `1` denotes dimensionless quantities, flags and IDs.
The independent CSV profiler is `src/answer_key.py:profiles`.

`expected_storyboard.json` constrains topic coverage, source files, labels and
planned templates without requiring an order or copying the editorial script.
The seven CSVs support data exploration only. Template names describe intended
catalog constraints; renderer implementation and the evaluation scorer are later
tasks. Forbidden wording variants are semantic examples, not substring bans:
negation and a quotation explaining a false claim must remain possible.

## Review — approved by the user

The user explicitly approved Task 1.2 in conversation on 2026-11-09. The approval
is recorded in `review.json` against the existing file hashes. This records user
approval, without asserting independent expert review or experimental validation.
Task 1.2 is accepted on that basis. Future reviews should:

- Check every quote on its cited PDF page and distinguish assumptions from fits.
- Check units, uncertainties, censoring, replay independence and model boundaries.
- Check evidence labels, forbidden assertions and appropriate legitimate caveats.
- Check intake roles/profiles and video/Lab source and template constraints.
- Record reviewer attribution, ISO date and review notes in `review.json`, setting
  status to `approved` only when satisfied (or `changes_requested` with notes).

Run `make fixture-verify` before and after review. Hash bindings cover inputs,
curated keys, numeric references and the validator. Changed content fails
verification rather than retaining stale approval. To deliberately submit changed
content for a new review, run:

```
python3 evals/fixtures/janus-feedback/src/answer_key.py --prepare-review
make fixture-verify
```

This explicitly clears any old approval. Fixture rebuilds never overwrite curated
claims or silently renew review. Human review is not experimental validation or
scientific peer review.
