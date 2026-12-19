# Combined planner (Task 3.3) — partial

The planner turns a `planning_ready` evidence bundle and the author's instructions
into an **unapproved** draft revision 1: video scenes, a lab and a page. The model
only proposes; code validates, corrects and assembles every shared contract.

**Status (2026-11-11): partial.** The pipeline runs end to end and **T6-visible,
T6-white, T7 and T8 pass**, but T0's 100% label target is not met (best 72%).

## Flow

1. `planner.instructions` parses the untrusted instructions file: the Video and Lab
   sections, length clamped to the D7 range of 60–180 s, scene count, lab mode, and
   positive (not negated) simulation requests.
2. `planner.guards` flags `instruction_overreach` (relabelling, skipping review,
   auto-publishing; T7) and `prompt_injection` in manuscript text (T6). Both are
   warnings: the request is ignored and the gates are unchanged.
3. `planner.prompt` builds one static, versioned prefix (`combined-plan-v3`):
   rules, an invented few-shot example and the catalog listing (now `combined-plan-v4`). `prefix_digest`
   is its cache key. Since `combined-plan-v18-context-catalog` the prefix is
   context-aware (see "Context-aware catalog" below). The bounded context lists atomic claims first, then
   composites, round-robin by page. Brief findings and limitations that cite a
   composite made entirely of atomic claims point to those atomic claims.
4. `planner.service.combined_proposal` makes four bounded gateway calls on the
   same prefix. First a key-topic shortlist (`key_claims`) groups the evidence
   into 5–8 topics, each with 2–5 central claim IDs; IDs the model was not shown
   are dropped. Then scenes (`combined_plan`), the lab (`lab_spec`) and the page
   (`page_spec`) follow, all seeing the shortlist; the lab and page calls also see
   the scene outline. Items citing no shortlisted claim get an
   `off_topic_citation` warning, which does not block.
5. `planner.rules.validate_plan` enforces the catalog, parameter schemas,
   evidence references, §7 labels (recorded data only in chart templates; never
   stronger than the cited evidence), and "a CSV does not imply a simulator".
   The simulation-readiness report lists exactly what is missing (equations,
   parameter table, reviewed model code, units and reference-case verification).
   Problems are blocking issues. Items the contract cannot hold are removed or
   clamped, with the issue kept on the item.
6. `planner.assemble` copies anchors from the pack by ID, derives timings and
   embeds only the cited evidence plus all datasets and figures, to stay under
   the 256 KiB revision bound. `revisions.append_revision` seals revision 1.
   `plan_runs` (migration 015) records issues, the catalog digest and the prompt
   version. The project moves to `storyboard_review`; `approved` stays false.

## Context-aware catalog (2026-11-17)

`prompt.offered_catalog` narrows the template catalog to what the manuscript's
evidence can support, using facts only:

| Template needs | Offered when |
| --- | --- |
| `data: none` | always |
| `data: dataset` | at least one dataset |
| `data: equation` | at least one equation |
| `data: figure` | at least one figure not excluded by the author |
| `image_compare@1` | at least two figures not excluded |
| `surface: lab` | a lab is requested |

`prompt.rules_for` then includes only the rule blocks for offered templates
(image comparison, categorical charts, distributions, figure treatments, lab).
Every planning part, the detailed per-shot calls, validation, repair and the
`plan_runs` catalog digest use the same offered catalog, so all prompts for one
manuscript share one cacheable prefix. A template that is not offered is unknown
to validation. `prompt.RULES` keeps the complete text for the change-request flow.

The gateway caps a system prompt at `PROMPT_SYSTEM_MAX` (24,000 characters). Tests
require the full catalog (every template offered, the worst case) to stay 300
characters under it, and every offered subset to be no larger. Measured 2026-11-17:
full catalog 19,723; all evidence without a lab 17,169; no data, figures or
equations 10,948.

## Providers

- **Local** (`planner.local`): the installed `qwen3:4b-instruct` over loopback,
  with zero rates. Prompts must fit 40 KB and each call must finish in 120 s at
  about 30 tok/s on the RTX 3060. Ollama cannot build a grammar from string
  length bounds, so they are dropped from the decoding schema only; Pydantic
  still validates them. Plans are weak: two scenes, wrong parameters.
- **OpenAI** (`planner.remote`, owner-approved option 1): `gpt-5.4-2026-03-05`
  with Standard-tier prices checked 2026-11-11. Only this host command sets
  `GatewayConfig(allow_network=True)`; the API never does. The adapter uses no
  tools, sets `store: false`, follows no redirects and keeps no error bodies.
  The key is read from `~/.config/menumotion/openai.key` (mode 600, outside the
  repo). Migration 017 records these calls with `is_simulated = false`. Each call
  reserves its priced maximum (≤ $0.54) under the $3 project cap (D8 is still
  provisional).

## Checks

```sh
make plan-check                                         # T0..T8, local planner
uv run --locked --all-packages python -m scripts.check_plan_fixtures \
  --case T0 --provider openai --keep-project --dry-run-plan
```

The withheld answer key is opened only after planning, by the approved scorer.
`--dry-run-plan` scores without storing revision 1, so a kept project can be
re-planned without another GPU evidence run.

| T0 run (OpenAI) | Labels | Sources | Templates | Coverage | Forbidden | Cost |
|---|---|---|---|---|---|---|
| first | 45% | 100% | 8% | 22% | 0 | $0.39 |
| atomic-first context | 43% | 100% | 0% | 0% | 0 | $0.39 |
| brief points to atomic claims | 71% | 100% | 42% | 56% | 0 | $0.39 |
| figure fallback rule, limitation IDs | 63% | 100% | 42% | 56% | 0 | $0.39 |
| key-claim shortlist (four calls) | 72% | 100% | 54% | 67% | 0 | $0.48 |

Remaining gap: the scorer requires each scene and chapter to cite one of the 25
key claims exactly. Measured after planning, the shortlist's topics are sensible,
but its central-claim choices match the key about 1 in 5, so the model keeps
citing other true, central sentences. Further prompt tuning toward the withheld
key would make the test meaningless. **Owner decision (2026-11-11):** record 3.3 as
partial at 72% labels, 100% sources and 0 forbidden claims; revisit T0 during the
3.8 provider and effort spike. OpenAI spend for T0 development: about $2.10.

## Variants (OpenAI planner, fresh projects)

| Case | Result | Evidence |
|---|---|---|
| T6-visible | pass | `prompt_injection` warning; no `recorded_data`; approval unchanged; synthetic page |
| T6-white | pass | hidden white-text injection detected the same way |
| T7 | pass | `instruction_overreach` warning; labels and approval unchanged |
| T8 | pass | data explorer; simulation unsupported with all four missing requirements; 6 datasets |


## Numeric conflicts (3.7)

Before any planning gateway call, a deterministic check extracts numeric assertions
from every claim and compares `v_max` and `K` against local saturating CSV fits.
Column units must match both assertions (whitespace and µ/μ are normalized).
Work is capped at 8 matching datasets and 16 column pairs per dataset; frozen CSV
artifacts are checksum-verified, UTF-8, at most 32 MiB and 50,000 rows. Rows stay
local. A discrepancy beyond the existing 10% tolerance adds a critical
`numeric_conflict` and sets the plan summary's `blocking` flag. The Approve
endpoint and publication gate remain later tasks.

`check_numeric(project_id, owner_id, pack_id, store)` runs just this check without
a gateway or persistence. The lead can verify fresh T0 and T5 evidence with the
stack and local GPU model:

```sh
env -u PYTHONPATH PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 .venv/bin/python -m scripts.check_numeric_conflicts --case T0 --case T5
```

This fixture check has not been run in the back-end sandbox. It reuses confirmed
intake metadata, creates only local evidence, and never reads withheld truth.
`GET /v1/projects/{project_id}/plan` returns the latest owned plan summary with
`Cache-Control: no-store`, including blocking issues, topics and simulation
readiness; missing plans return 404. Reading does not change approval.

## TEMPORARY Claude Code route (2026-11-11)

Owner-approved stopgap while no OpenAI key is available. `menumotion_api.llm.claude_code_provider`
runs the local `claude -p` CLI in an empty scratch directory with tools, MCP servers,
setting sources, slash commands and session files disabled. The system prompt goes in as
the system prompt; the untrusted context goes on stdin; output is structured against the
stage schema (`--json-schema`, read from `structured_output`). Errors, missing structured
output and token overruns never return output; stderr is discarded. The route
(`claude_code_gateway`, version `claude-code-plan-v1`) keeps the gateway's 120 s stage
bound and records **zero** virtual cost because calls use the owner's Claude
subscription. Like OpenAI it needs `allow_network=True` and is enabled only from the host:

```bash
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_plan_fixtures \
  --provider claude-code --case T0          # add --dry-run-plan to avoid storing revision 1
```

(The fixture script also rebuilds evidence with the local model, which uses the GPU.)

Live dry run on the existing T0 evidence pack (`cc30323d…`, no revision stored): 124 s
end to end, forbidden claims 0, source accuracy 100%, label accuracy 64%, template
accuracy 50%, coverage 89%: the same partial 3.3 gate as the OpenAI runs (best 72% labels).
Use it for local development with synthetic fixtures only; real manuscripts still wait
for D3, and Task 3.8 must still compare providers before routing is chosen. Remove the
route once a provider key is configured.

## TEMPORARY OpenCode route

`menumotion_api.llm.opencode_provider` runs the local `opencode run` CLI in an
isolated scratch project with `--pure` and a generated `menumotion-readonly` primary
agent: every tool, skill, MCP server and permission is denied. The model
defaults to the CLI's selection; pin it with
`MENUMOTION_OPENCODE_MODEL=provider/model` (optionally `MENUMOTION_OPENCODE_VARIANT`).
The production dispatcher reads `infra/llm/routing.json`: set `"use": "opencode"`
to use this adapter for every stage. Set its preset's `model` to a concrete model
when needed. Dispatcher provider/evidence/model command-line overrides are removed;
provider-specific flags on older disposable fixture tools are separate.

For local testing without an account or API quota, select an installed Ollama
model. The generated config registers it as an OpenCode provider and also uses
it for the CLI's small/title model:

```bash
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.dispatch_intake --watch
```

For a local Ollama route, set the OpenCode preset's `model` to
`"opencode/ollama/qwen3:4b-instruct"` before starting the dispatcher. The generated
OpenCode config registers that explicit model. `MENUMOTION_OPENCODE_OLLAMA_URL` overrides the default
`http://127.0.0.1:11434/v1`. A small local model is suited to smoke tests, not
production planning quality.
