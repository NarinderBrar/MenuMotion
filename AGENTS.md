# Agent notes for MenuMotion

Shared rules for every coding agent working in this repo (Claude Code, Codex, agy,
OpenCode). Keep this short; detailed how-tos live in `docs/` (index:
`docs/subsystems/Local_Live_Checks.md`).

## Running things

- Use the make targets; they wrap `uv run --locked --all-packages`:
  `make verify [ONLY=py|js]`, `make rebuild [IMAGES="..."]`, `make stack-up`,
  `make workers`, `make worker PROJECT=<uuid>`, `make integration`.
- Run Python tools with `env -u PYTHONPATH` (a system PYTHONPATH breaks pytest plugins).
- Tests use fake providers only.

## No LLM calls by agents; the owner tests in Chrome

- **Strictly no LLM calls** from Python, tests, scripts, spikes, smoke checks or
  one-off commands run by an agent. That includes `--live` scripts (for example
  `scripts.spike_generated_manim`), direct `claude -p` / `codex` / `opencode` calls,
  and starting `scripts.dispatch_intake`. The owner runs the dispatcher.
- **Always ask the owner to test in Chrome.** When a change needs a real model or an
  end-to-end check, finish the code, run `make verify` (fake providers only), rebuild
  what changed, then ask the owner to test it in Studio through Chrome. Give concrete
  steps: which project or paper, what to click, and what to look for.
- Never fall back to a script when Chrome isn't connected; ask the owner to connect it.
- After the owner's Chrome run, agents may read results from the database, logs and
  artifacts to report on them.

## Docker images and runtime fingerprints

Sandbox images refuse work when their source fingerprint differs from the API's.
The API stamps a hash of the sources into each job; the sandbox recomputes it from
its own copy and rejects on mismatch. A stale image looks like a job failure, not a
build problem.

| You changed                                                                                                             | Rebuild                                                                   | Symptom if you don't                                              |
| ----------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| `composition.py`, `compose_sandbox.py`, `motion_renderer.py` (agent), `preview_stamp.py` or `planner/animatic.py` (api) | `make rebuild IMAGES=compose`                                             | `Stopped: Composition rejected...` from `make workers`            |
| Adapter / render code (`adapters/`, manim, matplotlib)                                                                  | `make rebuild IMAGES="manim matplotlib"`                                  | `Adapter rejected the render specification`; scenes keep retrying |
| Parser (`make parser-build` rewrites `infra/parsing/runtime.json`)                                                      | `docker compose build api && docker compose up -d --no-deps api pipeline` | `Offline parser failed: RuntimeError`                             |
| Any API/service Python                                                                                                  | `make stack-up`                                                           | Old behaviour keeps running                                       |

Rules:

- **Order matters.** Sandbox images are built `FROM menumotion-services:local`, so
  services comes first, then the sandbox images, then restart the stack.
  `make rebuild` does this in the right order.
- **Never** `make rebuild IMAGES=services` or a plain `docker build` of
  `services.Dockerfile`. Without `--target services` it tags the CPU-smoke stage
  as `menumotion-services:local` and the API exits. Use `make stack-up`.
- To check a fingerprint, compare it across the working tree and both images, e.g.
  `docker run --rm --entrypoint python menumotion-compose:local -c "from menumotion_agent.composition import runtime_version; print(runtime_version())"`.

## Keep the disk free

Every rebuild leaves old image layers and build cache behind, often 15–25 GB per
full `make rebuild`. On 2026-11-19 three rebuilds filled the disk: the next rebuild
failed halfway, Postgres had to recover, and agent tools lost all command output.

- Before `make rebuild` or `make stack-up`, check `df -h /`. Under 30 GB free, run
  `docker image prune -f` and `docker builder prune -f` first. They remove only
  dangling images and build cache; the tagged `menumotion-*:local` images stay.
- Never run `docker system prune -a`, `docker image prune -a` or `docker volume prune`.
  They delete images other projects use and can delete the Postgres data volume.
- Remove a worktree once its branch is merged (`git worktree remove <path>`); each
  carries its own `.venv` and `node_modules`.
- Leave `.cache/` alone: it holds tool caches (uv, pnpm, Playwright, Blender) that
  make later builds and checks fast.

## Intake and planning

- Evidence review and planning for queued requests belong only to the host dispatcher
  (`scripts.dispatch_intake`). The API's built-in loop (`intake_lifespan`) only does
  deterministic intake work. It has no planner, and its fixture evidence route builds
  packs that are never planning-ready for a real paper.
- The host reuses an evidence pack only if it came from its own route
  (`evidence_mode`), so a pack from another route can't block a real review.

## Database

- After any migration, rebuild the API, run `make db-migrate`, then `make integration`
  before handing off. A new column on a table loaded into a strict pydantic model
  breaks every lookup until the model gains the field.
