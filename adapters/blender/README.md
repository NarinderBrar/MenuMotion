# blender

The reviewed Blender adapter runs `hero_object_closeup@1` in an offline CPU
sandbox using Blender 4.5.16 LTS and Cycles. The first procedural kits are a layered
Ti/Fe/Pt tubular microbot with exterior/cutaway views and a Janus sphere.
Supported actions include cargo
pickup/release, transport, propulsion and illustrative magnetic steering, with
static, dolly and orbital cameras. These are labelled illustrations.

Other geometries require a reviewed kit extension. Unsupported production scenes
fail explicitly; a storyboard sketch cannot silently replace a Blender scene.
The official Blender binary is pinned by SHA-256 and includes OpenImageDenoise.
This backend uses adaptive sampling and CPU denoising. GPU rendering is not enabled.

Build with `make rebuild IMAGES="blender manim matplotlib compose"`. Run the
offline sandbox benchmark with:

```bash
env -u PYTHONPATH UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --all-packages \
  python -m scripts.check_detailed_rendering --kit blender
```

Add `--final` for 1080p samples. The benchmark makes no model calls and writes
private local images and a provenance report under `.cache/detailed-rendering`.

The shared adapter protocol and sandbox live in [`services/agent/src/menumotion_agent/adapters/`](../../services/agent/src/menumotion_agent/adapters/); this folder only points there.
