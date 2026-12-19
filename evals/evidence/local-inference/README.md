# Installed-model evidence evaluation

Task 3.2 passed its **local synthetic T0 automated gate**. The
[accepted result](results/20261110-accepted.json) records three fresh runs, each
25/25 reference claims and 100% source quote matching, across 105 successful,
usage-confirmed loopback calls. The [brief](results/20261110-brief.json) remains
unapproved. Owner-confirmed intake metadata is in [T0-intake.json](T0-intake.json).
The earlier [failed result](results/20261110.json) is retained as history.

```sh
make evidence-t0-check
# Add --keep-project when invoking the script directly to retain the fixture:
uv run --locked --all-packages python -m scripts.check_t0_evidence --runs 3 --keep-project
```

This full check uses actual upload, gVisor ingestion/parsing, intake corrections,
frozen sources and gateway auditing. Separate evaluation contexts force fresh
calls without changing source inputs. Postprocessing can reuse these accepted
classifications only after ownership and every original wire hash are checked;
that is zero-call rematerialization, not an additional inference run. All three
final packs retain 25/25 recall and 100% quote matching, with 399 complete claims,
8 caption-linked figures and 7 datasets each. Extra quotations still need review.
Scientific approval and real-paper validation are not established.

The standalone diagnostic below does not apply owner metadata corrections and
cannot itself freeze intake or approve a brief.

The evaluator reads the actual T0 parser report only after checking its runtime,
source inventory and every upload SHA-256. It sends manuscript pages and
code-enumerated source spans to an already-installed local model. The model
selects IDs/roles; code binds quotations to the original source/page and verifies
them. The withheld claim key is opened only after generation for scoring.

```sh
uv run --locked --all-packages python -m scripts.evaluate_local_evidence --runs 3
```

Every invocation creates a separate cache directory; each run invokes the model
independently. Page caches are confined to that logical run. The gate requires
three complete runs with at least 90% exact reference-claim recall and 95% source
quote matching. Extra source-matching quotations still require scientific review.
This diagnostic never bypasses the frozen-intake gate or approves a brief.

The earlier failed run matched **13/25 claims (52%)** and **231/231 source quotes
(100%)**, so remaining repeats were stopped after its failure. Three complete
runs were **not** obtained for that earlier evaluation and its acceptance is false. Neither scientific relevance
nor precision of the extra quotations has been established. No model download,
external provider or paid API call was used. The default model and its digest are
recorded so results do not rely on an unpinned alias alone.

The [local evidence documentation](../../../docs/subsystems/Local_Evidence_Pack.md)
describes private media jobs, the audited host command, model boundary and smoke
checks. GPU timings in the JSON are observations of this local run, not a hardware
performance or cost comparison.
