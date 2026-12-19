# Stage-based LLM provider architecture

MenuMotion stages depend on one structured inference contract. An API adapter and an
agent adapter are interchangeable implementations of that contract. A stage
owns its prompt, input context, output schema, and scientific validation. It
does not need to know how the model is authenticated or invoked.

```text
Evidence / Data / Key topics / Planning / Lab / Page / Revision
                            |
                   Gateway.run(stage, ...)
                            |
          Stage route: provider + model + limits + fallbacks
                            |
                   Provider.generate(request)
                   /                      \
         Built-in API/CLI adapter      Command wrapper
         OpenAI, Claude, OpenCode, agy, Codex  custom agent/API
                   \                      /
                    ProviderResponse JSON
                            |
            Gateway schema validation, ledger and cache
                            |
                Stage-specific scientific validation
```

## Existing foundation and new composition boundary

- `llm/types.py` defines `Provider`, `ProviderRequest`, `ProviderResponse`, `Stage`,
  `Route`, and `StageConfig`. The interface is synchronous structured inference.
- `llm/gateway.py` handles durable requests, schema validation, idempotency, cache,
  reservation/settlement, deadlines, retries, and explicit fallbacks.
- `llm/runtime.py` loads host-owned JSON, registers providers, validates stage
  references/network policy/OpenAI rates, and builds one gateway. Provider and
  stage definitions are separate: many stages may share one provider, or use
  different providers and models.
- `llm/command_provider.py` invokes a trusted wrapper without a shell, using a
  temporary working directory, bounded stdout, a deadline, and process-group
  cleanup. The wrapper handles its agent's native protocol.

The existing Claude Code, OpenCode, and OpenAI adapters are retained.
`llm/agy_provider.py` adds native Antigravity structured inference with a
dedicated agent, only an internal response tool, no MCP inheritance, and explicit deny rules. Their
native flags and response parsing stay within those adapters. Low-level stage
factories and disposable fixture utilities remain available for compatibility.
The production dispatcher always uses the central routing file and rejects
provider/model/evidence command-line overrides.

## Project token usage

Open **Token usage** in the project bar on Preferences, Prompt, Storyboard,
Render, or Review. The panel refreshes every five seconds while open and reports
all recorded calls for the project's lifetime, including previous runs, failed
attempts, retries, fallbacks, repairs, and revisions. File uploads and video
rendering do not themselves consume LLM tokens; model calls triggered around
those operations appear under their inference stages.

`GET /v1/projects/{project_id}/llm/usage` returns real-use totals, stage totals
ranked by token usage, prompt/provider/model groups, simulated-use totals, and
saved-response cache hits. `input_tokens` already includes cache reads and cache
writes; the cache breakdown must not be added again. Output tokens are the
provider-reported output category. Missing usage is explicitly counted as
unknown, and running attempts are shown separately. Reported tokens survive
response rejection for exceeding limits. Existing records with missing counts
cannot be reconstructed. Simulated calls are excluded from real-use totals;
Ollama loopback inference is included even though its budget is simulated.
These are token counts, independent of subscription billing or configured prices.

## Configure and run

Use `infra/llm/routing.json`. Its `"use"` line selects a shared preset for every
stage. Presets contain provider, model and effort; stages contain only limits.
The shipped selection is Codex (`codex`) with model `gpt-6.1-sol` and medium
reasoning effort. Zero rates mean zero token-based charges in MenuMotion's ledger; they do not assert that
the underlying subscription or service is free.

```sh
env -u PYTHONPATH uv run --locked --all-packages python -m scripts.dispatch_intake --watch
```

Use `--project <UUID>` instead of `--watch` for a single project. The configuration
is loaded once at startup; restart the dispatcher after changing it. The config
path and command definitions are trusted host configuration, never HTTP input.
The HTTP self-check remains fixture-only.

The watcher prints its routes at startup, an idle message when no eligible work
is queued, and another idle status every 30 seconds while polling every two
seconds. It reports project/stage starts and finishes, plus evidence page/batch
progress. An idle watcher does not create projects or invoke models. Upload a
paper in the Studio and complete its intake to queue processing. Restart an
already-running watcher to pick up code or configuration changes.

The dispatcher requires explicit routes for `data_triage`, `evidence_pack`,
`draft_instructions`, `figure_analysis`, `key_claims`, `combined_plan`, `lab_spec`,
`page_spec`, and `scoped_revision`.
Other `Stage` values can be configured for callers that invoke them, but this
change does not add new processing stages or replace the existing role heuristic.

The planner reads output choices from the frozen intake. Video-only jobs call
the key-topic and scene stages, and skip both `lab_spec` and `page_spec`. A
disabled optional stage cannot block video planning. The shared project schema
still requires page metadata, so video-only plans retain a deterministic video
link without generating research-page text. Output choices are stored in the
plan summary and included in gateway request identities. The intake screen keeps
checking paused planning requests so it observes recovery by a host retry.

To switch every stage from Codex to Claude Code, change only `"use": "codex"`
to `"use": "claude-code"`, then restart the dispatcher. Use `"opencode"` to
select that preset instead. The selected gateway is shared by early reading,
evidence, instruction drafting, planning, lab/page generation, revisions and all
generated-animation calls. Per-stage provider overrides are rejected by the
compact routing format. The stage schemas and business logic stay the same.

Codex uses the native `codex` adapter. Custom agents can use `adapter: "command"`
with an absolute command argument list implementing the wrapper protocol below.
Pointing `command` directly at an arbitrary agent executable will not work unless
it already implements that protocol.

Built-in adapter names are `fixture`, `openai`, `claude-code`, `opencode`,
`agy`, `codex`, and `command`. Registration names are arbitrary, so two registrations may
use the same adapter with different command wrappers. Built-in external adapters require
`allow_network: true`; command wrappers default to `network: true`. Use `false`
only for a wrapper that actually performs local-only inference. This declaration
is policy metadata, not network isolation.

An OpenAI route must use one of the models and matching rates in
`openai_provider.RATES`; credentials still use that adapter's private key file.
Additional API providers can implement `Provider` and register a new factory in
`runtime.py`, or use a command wrapper. No generic API compatibility is assumed.

Scene drafting (`combined_plan`) has a 600-second total deadline and a
300-second limit per attempt, with at most two attempts. This leaves time for a
schema correction after a slow first draft. Other example stages retain their
120-second total deadline. `timeout_seconds` always covers the entire stage;
`attempt_timeout_seconds`, when set, limits each invocation within that deadline.
Retries never extend the original deadline. Both settings are bounded at 600
seconds, and an attempt limit cannot exceed the total. The watcher reports both
limits at startup; restart it after changing the configuration. Retry a stopped
project explicitly to use the new limits; no project is automatically requeued.

## Wrapper protocol

Stdin contains exactly one serialized `ProviderRequest`. It includes:

```json
{
  "stage": "combined_plan",
  "model": "custom/default",
  "effort": "medium",
  "prompt": "Versioned system instructions, output schema and untrusted context",
  "output_schema": {"type": "object"},
  "max_input_tokens": 120000,
  "max_output_tokens": 16000,
  "timeout_seconds": 120,
  "tools": [],
  "tool_choice": "none"
}
```

Stdout must contain exactly one `ProviderResponse` JSON object, with the model's
JSON answer encoded as a string in `output`:

```json
{
  "stop_reason": "stop",
  "output": "{\"scenes\":[],\"notes\":[]}",
  "usage": {"input_tokens": 100, "output_tokens": 50},
  "tool_calls": []
}
```

The answer above illustrates the envelope, not a scientifically valid plan.
Use `refusal`, `max_tokens`, or `tool_use` when appropriate. Input token counts
must exclude the separately reported cache-read/cache-creation categories.
Return `usage: null` when counts are unknown, rather than inventing zero usage;
the gateway conservatively charges the full reservation. Nonzero exit status,
invalid protocol output, excessive stdout, or timeout become normalized provider
failures; stderr is discarded and raw diagnostics are not persisted.

A wrapper must authenticate through its own supported mechanism, separate trusted
instructions from source context, disable tools/MCP and unintended session reuse,
map model/effort, enforce the token ceilings, normalize usage/stop reasons, and
return the envelope. If a backend cannot meet those requirements, it needs a
different execution contract before being enabled for these stages. A temporary
cwd is not an OS sandbox. This adapter targets the existing Linux host runtime.

## Routing and validation rules

Stage configurations retain the existing bounded retries and fallbacks. For
example, `fallbacks` can select a second provider on `unavailable`, while
`max_attempts` bounds the total number of primary and fallback attempts. Both
routes must be registered and priced within the request/project limits. No
fallback is enabled implicitly, including a fallback to a paid API.

Gateway schema validation and the existing scientific validation apply to every
backend. Agent tools do not bypass review gates or write project state. This
architecture uses agents as inference backends; autonomous repository editing or
tool workflows would need a separate contract.

The runtime hashes the full provider/routing definition into the gateway version,
so command and adapter changes invalidate cached output. Version wrapper paths
or bump `gateway.version` when changing a wrapper's contents or externally
selected defaults; executable contents and environment variables are not hashed.

Configured evidence extraction currently supports text only. Existing loopback
vision remains on its existing path. Configured evidence records request IDs and
uses the gateway ledger for costs instead of claiming a fixed zero financial
cost. Evidence model metadata names the primary route; fallback attempts are
recorded individually in `llm_calls`.

## Verification

Evidence extraction enforces an exact span-ID set in both its provider schema
and gateway output validation. Missing, extra, or invalid classifications become
`invalid_output` and use only the configured bounded retries. They cannot enter
the success cache. The evidence prompt and request versions were updated so
previously cached incomplete selections are bypassed without deleting audit data.

`tests/test_llm_runtime.py` exercises mixed routes, startup validation, configuration
hashes, evidence gateway injection, and real offline subprocess round trips,
including malformed replies, output overflow, timeout, and missing executables.
No inference credentials or model calls are required by those tests.

## Codex adapter

`llm/codex_provider.py` invokes `codex exec` in a fresh scratch directory with
`--ignore-user-config`, `--ignore-rules`, `--ephemeral`, `--skip-git-repo-check`,
and the read-only sandbox. Authentication still uses the local Codex login.
This requires a CLI supporting those flags; older versions fail closed.
The adapter replaces coding instructions with the trusted stage system prompt,
disables project instructions and skill instructions, clears MCP configuration,
and disables shell, apps, delegation, image, browser, computer, and hook features.
Web search is disabled. Observed tool items cause the result to be rejected.
The scratch cwd is not itself an OS sandbox.

The untrusted context is passed on stdin; schemas and trusted instructions use
scratch files, avoiding the per-argument size limit. The CLI receives a strict
`json_output` string envelope because stage schemas allow free-form dictionaries
and optional fields outside the strict schema subset. The complete stage schema
is included in the trusted instructions; the adapter decodes the JSON string and
the gateway validates it against the original stage model. Model and reasoning effort
come from the route. JSONL parsing requires a completed turn and a JSON object
answer; cached input is subtracted from total input for disjoint usage accounting.
Missing usage stays unknown. The shared process transport bounds stdout, applies
the request timeout, discards stderr, and cleans up the process group.
Output token ceilings are checked after generation, rather than enforced by a
CLI generation flag. Existing gateway schema checks still validate the result.

See the [Codex non-interactive documentation](https://developers.openai.com/codex/noninteractive)
and [configuration reference](https://developers.openai.com/codex/config-reference).
All adapter tests use fake output; they do not use inference quota.
Restart the host dispatcher to load new routes. Failed projects require an
explicit retry with `--project <UUID> --llm-config services/api/llm-routing.example.json`.

## Antigravity adapter

The `agy` adapter invokes single-prompt print mode (`agy -p`) for each request,
so each request starts a fresh conversation. The prompt is passed as an argument
with a 120,000-byte bound; the schema is passed as a scratch-file path. A scratch `.agents/agents/menumotion-json.md`
contains the trusted system instructions, with `tools: [finish]`, `subagent: false`,
and `inheritMcp: false`. Session settings deny file access, commands, URLs, and
MCP, and a workspace PreToolUse hook denies every tool except the internal
`finish` response envelope. Some installed CLI
versions still advertise built-in tools with a custom primary agent, so the
adapter also rejects results containing observed external tool attempts. These use
Antigravity's documented [agent configuration](https://antigravity.google/docs/subagents?tab=cli)
and [permission rules](https://antigravity.google/docs/permissions).

The route's model and effort are passed explicitly to `agy`. The legacy
`MENUMOTION_CLAUDE_BACKEND`, `MENUMOTION_AGY_MODEL`, and `MENUMOTION_AGY_EFFORT` environment
switches have been removed from the Claude adapter; select `adapter: "agy"` in
the routing configuration instead. Calls are audited as provider `agy`.
There is no automatic fallback to Claude or OpenCode. To select another model,
use a name listed by `agy models` in the stage's `primary.model`.

Gemini model names that include an effort suffix must match `primary.effort`:
`gemini-3.8-flash-low` requires `low`, for example. The runtime rejects mismatches
at startup, before a request can be sent. The Codex example uses low effort throughout.
After changing routes, restart the watcher. A project that already failed is not
automatically requeued by a restart; retry it explicitly with
`--project <UUID> --llm-config services/api/llm-routing.example.json`.

The adapter parses the final structured result, normalizes cached input usage,
rejects observed tool calls, and uses the shared bounded process transport.
Missing usage remains unknown. Output token limits are checked after generation;
the installed agy CLI has no documented token-ceiling flag, so these limits do
not guarantee that its underlying service stops generating at that ceiling.
