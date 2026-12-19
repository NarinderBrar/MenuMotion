# Local structured-output gateway

For shared agent/API registration and per-stage host routing, see
[LLM provider architecture](../LLM_Provider_Architecture.md). The configurable host
dispatcher supports the existing adapters and custom JSON command wrappers.

The production dispatcher selects its provider through the `"use"` line in
`infra/llm/routing.json`. Start it with `python -m scripts.dispatch_intake --watch`
under the usual locked environment, then restart it after changing that line.
Every active stage shares the configured gateway, including early paper reading,
instruction drafts, figure analysis, revisions and animation regeneration. The
dispatcher rejects legacy `--provider`, `--evidence` and `--model` arguments.

Task 3.1 introduced a **fixture-only, provider-neutral gateway**. Its HTTP
self-check still uses fixed responses to exercise refusal handling, validation,
caching and budget accounting. Task 3.2 added an explicit host-only command for
actual inference through an already-installed loopback model, with zero
financial rates. Task 3.3 adds an owner-approved, opt-in external provider
(OpenAI) for combined planning only; the HTTP self-check and API routes remain
network-isolated. T0 scientific acceptance remains pending. See
[Local_Evidence_Pack.md](Local_Evidence_Pack.md) for the loopback host command
and limits.

## Configuration and provider boundary

`menumotion_api.llm.types` defines stage routes for ambiguous roles, evidence, key
claims (`key_claims`, a key-topic shortlist before planning), combined
planning, scene parameters, LabSpec, PageSpec, scoped revision, claim checks and
visual QA. Each route has an explicit model and effort, integer virtual token
rates, input/output ceilings, request cap, timeout, total attempt bound and
optional fallback routes. Defaults use `fixture/...` model names. These names
are not claims about an installed or available scientific model.

`GatewayConfig.allow_network` is a strict `bool` defaulting to `False`; network
providers are refused unless a host command opts in. The HTTP self-check and all
API routes still use the default (no network), creating only `FixtureProvider`.
The core refuses to dispatch any injected provider whose external `network` flag
is true when `allow_network` is false. The trusted `ollama_loopback` adapter uses
stdlib HTTP with a fixed numeric loopback endpoint, no proxies/redirects or
model pulls, and installed-model metadata/digest checks. It is registered only
by the explicit host evidence command; the HTTP self-check cannot select it. Its
call records represent actual local inference, while `is_simulated` still
describes virtual financial accounting.

Each request contains a versioned system prompt, output JSON schema, and
canonical JSON context in an explicitly untrusted block. No tools or chat
history are accepted. The conservative local input check counts UTF-8 bytes
against the input-token ceiling. This is a local bound, not a measured provider
tokenizer.

## Opt-in external provider (OpenAI)

Owner-approved on 2026-11-11 for Task 3.3 planning only, `planner.remote` is the
only place that sets `allow_network=True`. The model is pinned to
`gpt-5.4-2026-03-05`. Standard-tier rates in `openai_provider.RATES` (input
$2.50, cached input $0.25, output $15.00 per 1M tokens, checked 2026-11-11)
define real pricing for the planner stages.

The provider uses Chat Completions with structured JSON output, `store: false`,
no tools, no proxies and no redirects. Provider error bodies are discarded to
prevent prompt echoes. The key is read from `~/.config/menumotion/openai.key`, which
must be mode 600 and lives outside the repository.

Usage normalization maps cached prompt tokens to `cache_read_input_tokens`,
uncached prompt tokens to `input_tokens`, and completion tokens to
`output_tokens` (reasoning tokens bill as output). Refusal, length and tool
calls are normalized: `stop` to `stop`, `length` to `max_tokens`,
`content_filter` or refusal messages to `refusal`, and `tool_calls` to
`tool_use`.

## Validation, refusals and retries

Successful responses must parse as finite JSON without duplicate keys and pass
strict Pydantic validation. Output schemas must forbid extra fields. Truncated,
refused, malformed or tool-use responses never enter the cache. Tool calls are
never executed. A refusal returns a clear message:

> The model declined this request. No output was accepted.

Call logs retain normalized `stop_reason`, status, model, provider, effort,
prompt version and token counts, including cache-read and cache-creation input.
They do not store raw provider errors or rejected response bodies. Requests keep
hashes and accepted structured output, without persisting raw source context.

Retries and configured fallbacks share one total bound of at most three attempts.
Refusal is not retried by default; the synthetic fallback check explicitly routes
one refusal to a second fixed fixture model. This tests application routing,
not any vendor's proprietary fallback feature. Each attempt receives only the
remaining overall deadline. Late results are rejected even if they validate.
Actual process/transport cancellation remains the adapter's responsibility.

## Simulated cost accounting

D8 ($3 cap) remains **provisional** and now bounds real spend for the opted-in
provider (reservation of the priced maximum before each call). The default
request cap is 100,000, and the plan's default $3 is represented as 3,000,000
micro-USD per project. Virtual rates for fixture routes remain deliberately
synthetic test ledger amounts.

Migration 017 drops the `is_simulated` CHECK constraint on `llm_calls`. Each
call records `is_simulated` per call (true for fixture/loopback, false for the
opted-in provider). Budget and outcome `is_simulated` is true only if every call
involved was simulated.

The gateway locks the owned project and reserves the priced maximum before each
attempt. Maximum input uses the highest of uncached/read-cache/write-cache rates;
output uses the configured maximum. Integer arithmetic rounds the final amount
up without floating-point currency calculations.

A finished attempt records its charge and releases its full reservation in the
same transaction. Effective usage is:

`charges + reservations − releases`

Both the project cap and the total request cap include prior attempts and any
outstanding reservations. Concurrent requests serialize their reservations under
the project lock, while provider execution happens outside database transactions.
A known not-sent attempt charges zero. Reported usage within bounds charges its
calculated amount. Unknown or excessive usage charges the full reservation
conservatively; it never silently refunds uncertain spend. Excessive usage also
rejects the output. Real providers must enforce the declared maxima: a simulator
cannot establish actual external billing guarantees.

Project deletion refuses an active gateway request. Explicit recovery finds only
expired requests, conservatively settles any outstanding reservation at its full
amount and fences late responses. Repeating recovery does not charge twice.
There is no automatic project expiry or newly chosen retention policy.

## Idempotency, cache and revisions

A request key is scoped to the project and bound to its input/configuration hash.
Reusing it for changed work returns 409; completed replays do not dispatch another
attempt. Concurrent identical input also returns 409 instead of duplicate work.

Successful memoization includes the project, stage, exact prompt/version,
canonical context, schema, complete routing configuration and project revision.
Only validated successful output is cached. A changed project revision fences an
in-flight result after usage is accounted; it cannot populate the cache. New
prompt/schema/config versions and other projects cannot reuse that entry.

Migration `011_llm_gateway.sql` adds requests, immutable cache entries, call-audit
fields, immutable ledger entries and the provisional project cap. All records
stay private in PostgreSQL and disappear with project deletion. No new
confidentiality or region decision is implied.

## API and self-check

The API shares the existing loopback Host/Origin boundary and no-store policy.
There is no arbitrary prompt, model, provider or budget-setting endpoint.

- `POST /v1/projects/{id}/llm-checks`, with the local request header and a unique
  `Idempotency-Key`: accepts a fixed scenario, stage and small nonce. Scenarios
  are `success`, `refusal`, `retry`, `fallback`, `invalid_output`, `tool_use` and
  `unknown_usage`. Only active synthetic projects can run checks.
- `GET /v1/projects/{id}/llm`: owned recent calls/requests and virtual spent/held/cap
  amounts. Fixture-only projects retain `provider_calls_enabled: false`; projects
  with loopback call records report `local_fixture_and_loopback` and
  `local_inference_observed: true`. `external_provider_calls_enabled` stays false
  and `cap_is_provisional` stays true. Local inference uses zero financial rates.
- `POST /v1/projects/{id}/llm-recovery`: explicit recovery of expired reservations.

The gateway is a reusable backend interface; it does not automatically clear
intake ambiguities or generate an Evidence Pack/storyboard. Dashboard activity
can show its persisted lifecycle events, but simulated checks are not scientific
results or production failures.

```sh
make stack-up
make check
make integration
make llm-smoke
```

`llm-smoke` uses HTTP to exercise fixed structured success, replay/memoization,
refusal, retry, fallback, invalid output, rejected tools and unknown usage. It
checks cache-token logs and reconciled budget, then deletes only its synthetic
project. Evidence is written under `.cache/gateway/`.

The isolated integration suite additionally checks concurrent cap enforcement,
per-request totals across retries, expired recovery with a late provider result,
revision fencing, owner/Host/Origin boundaries, project cache isolation,
prompt/schema invalidation, duplicate keys, non-finite JSON and excessive usage.
No remote CI acceptance or provider evaluation is established by these tests.
GitHub Actions remains disabled at the user's request.

Verified locally on 2026-11-10: all eight new unit cases and 18 new integration
cases passed. `make check` passed 14 JavaScript and 292 Python tests (102 skips:
99 live integration cases plus three optional DuckDB cases). All 99 integration
tests passed separately. `make llm-smoke` passed 11 fixed attempts, reported zero
held budget and 99,008 **virtual** micro-USD charged, and removed its synthetic
project. No inference or paid request occurred. The local Task 3.1 done-when is
satisfied; model quality, final D8 policy and Task 2.7's outstanding acceptance
remain separate work.
