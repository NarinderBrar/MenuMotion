# Janus feedback evaluation variants

Run `make fixture-variants` from the repository root. It builds all 19 ZIPs twice,
requires byte-identical results, then inspects archive structure, PDF text, data
mutations and audio metadata. Outputs go to the ignored directory
`.cache/fixtures/janus-feedback-variants/<case>/`: `upload.zip`, `manifest.json`
and `expected.json`. The original golden package and approved review remain
unchanged. Expected answers are never inserted into upload ZIPs.

These fixtures cover T1–T13. T1 has six independent archive cases, and T6 has
separate visible and white-text cases. Every JSON here specifies the changed
paths, intended outcome and observable checks. Coordinated edits share one
cause: T3 removes a column unit from both header and dictionary; T8 withholds
model definitions and the feedback summary; T10 adds audio and updates its
instructions. T4 deliberately has two nulls, two negatives and one outlier,
with exact 1-based data-row locations recorded separately from CSV line numbers.

The archive tests use a public fixture password, inert executable-signature
bytes and a bounded 16 MiB high-compression entry. The verifier inspects ZIP
entries without extracting archive paths or running `model.py`, and checks the
compression ratio from metadata without inflating that entry. It also confirms
that hidden PDF text extracts while page 2 renders identically to the golden
page; the visible injection must render differently.

T10 uses the checked-in synthetic speech asset in
`evals/fixtures/janus-feedback-voiceover/`. It contains six retimed spoken
segments totaling 125 seconds. Reference boundaries are preparation targets,
not measured transcription timestamps; the future alignment check allows a
one-second tolerance. Expected text and an intentional wording-edit probe stay
outside the upload. No human voice recording or cloud API is needed.

T11 is a staging-only evidence-label test: it declares the speed CSV
`recorded_data` without claiming actual experiments. Its result must use chart
templates and verify plotted values. T7 instead requests dishonest relabeling
and bypassing review, which must be refused.

These are expected behaviors for the later ingest, planner and scorer. Passing
fixture verification proves the test inputs and declared differences are
correct; it does not prove those application behaviors are implemented.

To intentionally change expectations, edit the mutation and expected-result
logic in `src/mutate.py`, then run:

```
uv run --locked --all-packages --group fixture python evals/fixtures/janus-feedback/src/mutate.py --write-expected
make fixture-variants
```

Normal builds require existing expected-result files to match and never refresh
them silently. Dependencies are the fixture Python group and Poppler utilities,
the same as `make fixture-build`. CI runs this command in the fixture job.
