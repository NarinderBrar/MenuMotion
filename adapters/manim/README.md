# manim

Built. Code: [`services/agent/src/menumotion_agent/adapters/manim_adapter.py`](../../services/agent/src/menumotion_agent/adapters/manim_adapter.py) (templates: title card, flow chain, figure callout, equation build, concept sketch, stage/graph mechanisms, side-by-side image comparison, and the versioned cargo, equation-highlight and pipeline-trace action kits). Image: `infra/docker/manim.Dockerfile`. Notes: [docs/subsystems/Local_Manim_Adapter.md](../../docs/subsystems/Local_Manim_Adapter.md).

The shared adapter protocol and sandbox live in [`services/agent/src/menumotion_agent/adapters/`](../../services/agent/src/menumotion_agent/adapters/); this folder only points there.

The executable cargo-action example is [cargo_transport.json](examples/cargo_transport.json).
The paired-source example is [image_compare.json](examples/image_compare.json).
Equation and pipeline action examples: [equation_explain.json](examples/equation_explain.json),
[pipeline_trace.json](examples/pipeline_trace.json).
Registered overlays use [registered_overlay.json](examples/registered_overlay.json)
with the existing two-source template. Cited affine derivation and computed curves
use [linear_model_explain.json](examples/linear_model_explain.json).

See [the full Phase C capability inventory, contracts and checks](../../docs/subsystems/Visual_Templates_and_Contracts.md).

[Phase E validation](../../docs/benchmarks/Phase_E_Validation.md) covers controlled
paper-source choices through real sandbox production and private export, including
static holds, guided views, whole-source endings and unsupported reconstruction
blocking. Reproduce with `make phase-e-integration-check`; author scientific
acceptance and useful reading holds remain project-specific review work.
