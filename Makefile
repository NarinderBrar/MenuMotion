export XDG_CACHE_HOME := $(CURDIR)/.cache
export UV_CACHE_DIR := $(CURDIR)/.cache/uv
export MPLCONFIGDIR := $(CURDIR)/.cache/matplotlib
# Ignore unrelated Python packages injected by the host shell (for example ROS).
export PYTHONPATH :=
export PYTHONNOUSERSITE := 1
# Local data root (papers, models). Override in your shell, e.g. export MENUMOTION_DATA=/path/to/MenuMotionData
MENUMOTION_DATA ?= $(HOME)/MenuMotionData

.PHONY: setup check test dev format

setup:
	pnpm install --frozen-lockfile
	uv sync --all-packages --locked

check:
	$(MAKE) contracts-check
	pnpm lint
	pnpm typecheck
	uv run --locked --all-packages ruff check .
	uv run --locked --all-packages ruff format --check .
	uv run --locked --all-packages mypy
	$(MAKE) test

test:
	pnpm test
	uv run --locked --all-packages pytest

# Until the Studio exists, dev watches TypeScript for errors.
dev:
	pnpm dev

format:
	pnpm format
	uv run --locked --all-packages ruff check --fix .
	uv run --locked --all-packages ruff format .

.PHONY: stack-up stack-down stack-logs db-migrate db-reset cpu-build cpu-smoke

stack-up: app-build lab-build
	docker compose up --build --wait --wait-timeout 180

.PHONY: refresh-stack refresh-services
refresh-services: app-build lab-build
	docker build -q -f infra/docker/refresh-services.Dockerfile -t menumotion-services:local .

refresh-stack: refresh-services
	docker compose up --no-build --wait --wait-timeout 180

stack-down:
	docker compose down

stack-logs:
	docker compose logs --follow

db-migrate:
	docker compose run --rm bootstrap

# Explicitly destructive: only this project's local database and object volumes.
db-reset:
	docker compose down --volumes
	$(MAKE) stack-up

cpu-build:
	docker compose --profile render build cpu-smoke

cpu-smoke:
	@docker info --format '{{json .Runtimes}}' | python3 -c 'import json, sys; runtimes = json.load(sys.stdin); sys.exit(0 if "runsc" in runtimes else "Missing gVisor runtime. Run: sudo bash scripts/install-gvisor.sh")'
	docker compose --profile render run --rm --no-deps cpu-smoke

.PHONY: integration
integration:
	MENUMOTION_INTEGRATION=1 uv run --locked --all-packages pytest tests/test_operations_integration.py tests/test_change_requests_integration.py tests/test_composition_integration.py tests/test_core_model_integration.py tests/test_dashboard_integration.py tests/test_evidence_integration.py tests/test_figure_lifecycle_integration.py tests/test_intake_integration.py tests/test_job_queue_integration.py tests/test_llm_gateway_integration.py tests/test_manim_integration.py tests/test_matplotlib_integration.py tests/test_parsing_integration.py tests/test_planning_estimate_integration.py tests/test_previews_integration.py tests/test_production_integration.py tests/test_published_projects_integration.py tests/test_render_jobs_integration.py tests/test_results_integration.py tests/test_revisions_integration.py tests/test_safe_ingest_integration.py tests/test_stack_integration.py tests/test_uploads_integration.py

	MENUMOTION_INTEGRATION=1 env -u PYTHONPATH uv run --locked --all-packages pytest tests/test_video_duration.py tests/test_scene_outcome_integration.py

.PHONY: scene-review-integration
scene-review-integration:
	env -u PYTHONPATH MENUMOTION_INTEGRATION=1 uv run --locked --all-packages pytest -q tests/test_scene_versions_integration.py tests/test_manim_integration.py -k "scene_versions or generated_manim_canned_source"

.PHONY: revisions-smoke
revisions-smoke:
	uv run --locked --all-packages python -m scripts.check_local_revisions

.PHONY: contracts contracts-check
contracts:
	uv run --locked --all-packages python -m menumotion_specs.generate
	node packages/spec-types/scripts/generate.mjs

contracts-check:
	uv run --locked --all-packages python -m menumotion_specs.generate --check
	node packages/spec-types/scripts/generate.mjs --check

.PHONY: security-setup security-dependencies security-secrets security-self-test security-image
security-setup:
	python3 scripts/security_scan.py setup

security-dependencies:
	python3 scripts/security_scan.py dependencies

security-secrets:
	python3 scripts/security_scan.py secrets

security-self-test:
	python3 scripts/security_scan.py self-test

security-image:
	python3 scripts/security_scan.py image --image "$(IMAGE)"

.PHONY: workflow-lint
workflow-lint:
	.cache/security/bin/actionlint -shellcheck=

.PHONY: fixture-build fixture-package fixture-verify
fixture-build:
	uv run --locked --all-packages --group fixture python evals/fixtures/janus-feedback/src/build_deliverables.py
	uv run --locked --all-packages --group fixture python evals/fixtures/janus-feedback/src/sync_contract_fixture.py
	pnpm exec prettier --write packages/spec-types/fixtures/project-v1.json
	$(MAKE) fixture-verify

fixture-package:
	python3 evals/fixtures/janus-feedback/src/package_fixture.py

fixture-verify:
	uv run --locked --all-packages --group fixture python evals/fixtures/janus-feedback/src/verify.py

.PHONY: fixture-variants
fixture-variants:
	uv run --locked --all-packages --group fixture python evals/fixtures/janus-feedback/src/mutate.py --check-reproducible
	uv run --locked --all-packages --group fixture python evals/fixtures/janus-feedback/src/verify_variants.py

.PHONY: scorer-check
scorer-check:
	uv run --locked --all-packages python -m scripts.check_eval_scorer

.PHONY: s4-capture
s4-capture:
	npm ci --ignore-scripts --no-audit --no-fund --cache $(CURDIR)/.cache/npm --prefix evals/spikes/s4-threejs-capture
	uv run --locked --with playwright==1.56.0 --with pillow==13.0.0 python evals/spikes/s4-threejs-capture/run.py

.PHONY: s5-browser-setup s5-check
s5-browser-setup:
	PLAYWRIGHT_BROWSERS_PATH=$(CURDIR)/.cache/ms-playwright uv run --locked --with playwright==1.56.0 python -m playwright install firefox webkit

s5-check:
	node evals/spikes/s5-lab-iframe/run.mjs

.PHONY: blender-spike-build blender-spike
blender-spike-build:
	python3 evals/spikes/s1-s2-blender/prepare.py

blender-spike:
	uv run --locked --with pillow==13.0.0 python evals/spikes/s1-s2-blender/run.py

.PHONY: studio-browser-check
studio-browser-check:
	uv run --locked --with playwright==1.56.0 python apps/studio/tests/profile_browser.py

.PHONY: jobs-smoke
jobs-smoke:
	uv run --locked --all-packages python -m scripts.check_local_jobs

.PHONY: upload-browser-check
upload-browser-check:
	uv run --locked --with playwright==1.56.0 python apps/studio/tests/upload_browser.py

.PHONY: preferences-browser-check
preferences-browser-check:
	env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/preferences_browser.py

.PHONY: operation-browser-check
operation-browser-check:
	env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/operation_browser.py

.PHONY: figures-browser-check
figures-browser-check:
	env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/figures_browser.py

.PHONY: phase-e-integration-check
phase-e-integration-check:
	env -u PYTHONPATH MENUMOTION_INTEGRATION=1 uv run --locked --all-packages pytest -q tests/test_figure_lifecycle_integration.py tests/test_revisions_integration.py tests/test_intake_integration.py tests/test_job_queue_integration.py tests/test_operations_integration.py tests/test_previews_integration.py tests/test_render_jobs_integration.py tests/test_composition_integration.py

.PHONY: phase-e-unit-check phase-e-artifact-check
phase-e-unit-check:
	env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_figure_workflow.py tests/test_phase_c_completion.py tests/test_numeric_conflicts.py tests/test_planner_numeric.py tests/test_planner_numeric_service.py tests/test_scientific_skills.py tests/test_production.py

phase-e-artifact-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.review_phase_e_artifacts .cache/phase-e/synthetic .cache/phase-e/microbots .cache/phase-e/darpsp

.PHONY: priority-charts-check
priority-charts-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_priority_charts

.PHONY: explain-actions-check
explain-actions-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_explain_actions $(if $(RESUME_PROJECT),--resume-project "$(RESUME_PROJECT)")

.PHONY: cargo-actions-check
cargo-actions-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_cargo_actions

.PHONY: figure-modes-check
figure-modes-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_figure_modes

.PHONY: storyboard-browser-check
storyboard-browser-check:
	env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/storyboard_browser.py

.PHONY: reading-browser-check
reading-browser-check:
	env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/reading_browser.py

.PHONY: ingest-build
ingest-build:
	docker build --build-arg SIGNATURE_REFRESH=$$(date -u +%Y-%m-%d) -t menumotion-ingest:local -f infra/docker/ingest.Dockerfile .

.PHONY: ingest-check
ingest-check:
	uv run --locked --all-packages python -m scripts.check_safe_ingest

.PHONY: ingest-smoke
ingest-smoke:
	uv run --locked --all-packages python -m scripts.check_local_ingest

.PHONY: parser-build
# Kokoro AI voice sandbox; the model files live outside the repo (see docs/subsystems/Local_AI_Voice.md).
KOKORO_MODELS ?= $(MENUMOTION_DATA)/models/kokoro
tts-build:
	rm -rf .cache/tts-context && mkdir -p .cache/tts-context
	cp infra/tts/tts_sandbox.py $(KOKORO_MODELS)/kokoro-v1.0.onnx $(KOKORO_MODELS)/voices-v1.0.bin .cache/tts-context/
	docker build -f infra/docker/tts.Dockerfile -t menumotion-tts:local .cache/tts-context
	rm -rf .cache/tts-context

parser-build:
	python3 scripts/build_parser.py
	python3 scripts/export_parser_runtime.py

.PHONY: parser-unit-check
parser-unit-check:
	uv run --locked --all-packages --with duckdb==2.0.0 pytest tests/test_parsing.py

.PHONY: parser-check
parser-check:
	uv run --locked --all-packages python -m scripts.check_parsing

.PHONY: parser-smoke
parser-smoke:
	uv run --locked --all-packages python -m scripts.check_local_parsing

.PHONY: intake-smoke intake-browser-check
intake-smoke:
	uv run --locked --all-packages python -m scripts.check_local_intake

intake-browser-check:
	uv run --locked --all-packages --with playwright==1.56.0 python -m scripts.check_local_intake --browser

.PHONY: intake-check
intake-check:
	uv run --locked --all-packages python -m scripts.check_intake

.PHONY: dashboard-browser-check
dashboard-browser-check:
	uv run --locked --all-packages --with playwright==1.56.0 python -m scripts.check_local_dashboard

.PHONY: llm-smoke
llm-smoke:
	uv run --locked --all-packages python -m scripts.check_local_gateway

.PHONY: evidence-media-build evidence-media-check
evidence-media-build:
	docker build --pull=false -t menumotion-evidence-media:local -f infra/docker/evidence.Dockerfile .

evidence-media-check:
	uv run --locked --all-packages python -m scripts.check_evidence_media

.PHONY: evidence-check evidence-smoke
evidence-check:
	uv run --locked --all-packages python -m scripts.check_evidence_fixture

evidence-smoke:
	uv run --locked --all-packages python -m scripts.check_local_evidence

.PHONY: evidence-t0-check
evidence-t0-check:
	uv run --locked --all-packages python -m scripts.check_t0_evidence --runs 3

.PHONY: plan-check render-check
plan-check:
	uv run --locked --all-packages python -m scripts.check_plan_fixtures

render-check:
	docker build -f infra/docker/render.Dockerfile -t menumotion-render:local .
	MENUMOTION_INTEGRATION=1 uv run --locked --all-packages pytest tests/test_render_jobs_integration.py

.PHONY: app-build
app-build:
	pnpm --filter @menumotion/studio build:app

.PHONY: workspace-browser-check
workspace-browser-check:
	uv run --locked --with playwright==1.56.0 python apps/studio/tests/workspace_browser.py

.PHONY: lab-build lab-browser-check
lab-build:
	pnpm --filter @menumotion/studio build:lab

lab-browser-check:
	uv run --locked --with playwright==1.56.0 python apps/studio/tests/lab_browser.py

.PHONY: page-render
page-render:
	node --experimental-strip-types packages/page/scripts/render.ts "$(SPEC)" "$(OUT)" $(if $(CONTEXT),"$(CONTEXT)")

.PHONY: previews-browser-check
previews-browser-check:
	uv run --locked --with playwright==1.56.0 python apps/studio/tests/previews_browser.py

# Task 4.7.8: rebuild menumotion-services:local first so the lab bundle digest matches the API.
.PHONY: labshot-build lab-thumbnails-check
labshot-build:
	docker build -f infra/docker/labshot.Dockerfile -t menumotion-labshot:local .

lab-thumbnails-check:
	uv run --locked --all-packages python apps/studio/tests/lab_thumbnails_check.py

.PHONY: compositor-t10-check
compositor-t10-check:
	MENUMOTION_INTEGRATION=1 env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_composition_integration.py

.PHONY: lab-storyboard-browser-check
lab-storyboard-browser-check:
	uv run --locked --with playwright==1.56.0 python apps/studio/tests/lab_storyboard_browser.py

.PHONY: lab-reference-long
lab-reference-long:
	node --experimental-strip-types packages/lab-science/reference/run.ts long

.PHONY: production-t0-check
production-t0-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_production

.PHONY: worker host-render-setup
# Local-only render mode without the sandbox (token plan Step 6): installs Manim and the
# pinned Blender; then run `MENUMOTION_RENDER_MODE=host make workers`.
host-render-setup:
	./scripts/host_render_setup.sh

workers:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.run_workers $(if $(MINUTES),--minutes $(MINUTES))

worker:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.run_worker --project "$(PROJECT)" $(if $(MINUTES),--minutes $(MINUTES)) $(if $(POOL),--pool $(POOL))

# Compact tooling (pattern from the RobotLens E2E orchestrator): one line per result.
.PHONY: verify rebuild lanes compare-images workers
verify:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.verify $(if $(ONLY),--only $(ONLY))

rebuild:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.rebuild $(if $(IMAGES),--images "$(IMAGES)") $(if $(SKIP_STACK),--skip-stack) $(if $(REFRESH_SOURCES),--refresh-sources)

lanes:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.lanes $(if $(BASE),--base $(BASE)) $(if $(LOGS),--logs $(LOGS))

compare-images:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.compare_images "$(BASE)" "$(CAND)" $(if $(DIFF),--diff $(DIFF))

.PHONY: reviewed-lab-browser-check
reviewed-lab-browser-check:
	env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/reviewed_lab_browser.py

.PHONY: generated-lab-browser-check
generated-lab-browser-check:
	env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/generated_lab_browser.py

.PHONY: submit-changes-smoke
submit-changes-smoke: ## Host-only disposable T0 scoped revision through mocked Claude Code
	env -u PYTHONPATH MENUMOTION_MOCK_CLAUDE_CODE=1 uv run --locked --all-packages python -m scripts.check_submit_changes --provider claude-code

.PHONY: snapshot-stills
snapshot-stills:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.snapshot_stills --project "$(PROJECT)" --out "$(OUT)" $(if $(FORCE),--force)

.PHONY: image-comparison-check
image-comparison-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_image_comparison $(if $(RESUME_PROJECT),--resume-project "$(RESUME_PROJECT)")

.PHONY: phase-c-unit-check
phase-c-unit-check:
	env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_phase_c_completion.py tests/test_image_compare.py tests/test_explain_actions.py tests/test_manim_adapter.py tests/test_planner_catalog.py tests/test_planner_prompt.py

.PHONY: phase-c-integration-check
phase-c-integration-check:
	MENUMOTION_INTEGRATION=1 env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_previews_integration.py

.PHONY: generated-manim-check
generated-manim-check:
	MENUMOTION_INTEGRATION=1 env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_manim_integration.py -k generated_manim_canned_source

.PHONY: generated-blender-check
generated-blender-check:
	MENUMOTION_INTEGRATION=1 env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_generated_blender_integration.py

.PHONY: model-frames-check
model-frames-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_model_frames

.PHONY: phase-d-unit-check phase-d-microscopy-check
phase-d-unit-check:
	env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_scientific_image_inputs.py

phase-d-microscopy-check:
	env -u PYTHONPATH uv run --locked --all-packages python -m scripts.check_phase_d_microscopy --benchmark docs/benchmarks/Phase_D_Microscopy_Input_v1.json --source "$(if $(SOURCE),$(SOURCE),.cache/phase-d/microscopy/20240123-mch_dblem-cells-6sexp-L1.tif)"

.PHONY: phase-d-pipeline-check phase-d-pipeline-inventory phase-d-pipeline-report phase-d-pipeline-pilot
PHASE_D_RUN_ID ?= phase-d-default
PHASE_D_COLLECTION ?= $(MENUMOTION_DATA)/Papers_50_Diverse
PHASE_D_PIPELINE := env -u PYTHONPATH uv run --locked --all-packages python -m scripts.capability_pipeline --run-id "$(PHASE_D_RUN_ID)" --collection-dir "$(PHASE_D_COLLECTION)"

phase-d-pipeline-check:
	env -u PYTHONPATH uv run --locked --all-packages pytest -q tests/test_phase_d_pipeline_*.py tests/test_planner_catalog.py

phase-d-pipeline-inventory:
	$(PHASE_D_PIPELINE) inventory

phase-d-pipeline-report:
	$(PHASE_D_PIPELINE) report

phase-d-pipeline-pilot: phase-d-pipeline-check
	$(PHASE_D_PIPELINE) inventory
	$(PHASE_D_PIPELINE) assess
	$(PHASE_D_PIPELINE) plan
	$(PHASE_D_PIPELINE) report
