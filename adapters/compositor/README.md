# compositor

Built. Code: [`services/agent/src/menumotion_agent/composition.py`](../../services/agent/src/menumotion_agent/composition.py) and `compose_worker.py` (joins scene plates, captions, voiceover and loudness into one MP4). Image: `infra/docker/compose.Dockerfile`. Notes: [docs/subsystems/Local_Composition.md](../../docs/subsystems/Local_Composition.md).

The shared adapter protocol and sandbox live in [`services/agent/src/menumotion_agent/adapters/`](../../services/agent/src/menumotion_agent/adapters/); this folder only points there.

Production can restart an unchanged storyboard after cancellation: cancelled
render/composition jobs receive fresh job identities; completed cached work remains
reusable. [Phase E validation](../../docs/benchmarks/Phase_E_Validation.md) exercises
this recovery through final review and private export, independently checks actual
frame count/rate/duration, and preserves access to historical candidates after edits.
