# S1/S2 findings — 2026-11-09

**Local GPU experiments passed; Task 1.10 remains partial.** The rented 24 GB GPU
comparison is deferred under the user's local-only constraint. No providers were
configured or paid APIs called. Task 1.8 still independently awaits actual Safari.

Evidence: [successful run](20261109T141505718483Z.json), generated with
`make blender-spike`. [Setup and reproduction](../README.md).

## Environment and scene

- Official Blender **4.5.15 LTS**, build `5afeabba6097`; archive SHA-256 checked on
  the host and inside the image against the pin from Blender's official checksum.
- GPU: NVIDIA GeForce RTX 3060 Laptop GPU, 6,144 MiB VRAM; driver 595.99.02.
- Container image: `sha256:91c5263eda2b547b275460265cad66c96ee31858b9cbb795bc99ac646d1e2943`.
- Synthetic hollow glass tube, fluid, brass rims, Janus sphere, ring and sixteen
  seeded bubbles. Bubble positions are evaluated at absolute time. This is an
  illustration, not a scientific model or a calibrated Blender/Three.js material kit.
- Non-root `runc` containers: no network, read-only root/code/jobs/template inputs,
  dropped capabilities, no new privileges, bounded RAM/CPU/PIDs/temp storage.
  Only explicit GPU devices and read-only NVIDIA driver/data files are exposed.
  No host runtime configuration, drivers or system packages were changed.

## S1: native headless EEVEE

Three 960×540 frames at 16 samples passed size/variation checks. The GPU platform
reported `NVIDIA GeForce RTX 3060 Laptop GPU/PCIe/SSE2`, vendor NVIDIA Corporation,
OpenGL `4.6.0 NVIDIA 595.99.02`. No display server, Xvfb, X socket or DISPLAY
environment was supplied. This is a local NVIDIA GPU pass, not software rendering.

Keep EEVEE available for fast previews after template-specific visual review.
The default EEVEE glass appearance differs visibly from the Cycles result in this
fixture; the benchmark does not establish parity or calibrate its refraction settings.

## S2: Cycles/OptiX timings

All nine Cycles PNGs passed dimensions and nonblank/variation validation. Device
enumeration selected the expected RTX 3060 **OPTIX** device; both CPU and CUDA
devices were explicitly disabled. OptiX denoising remained enabled. Fixed samples,
seed 42, AgX and persistent scene data were used. Samples are at 0, 0.5 and 1 seconds
in every quality tier, with reference frame labels 1, 16 and 31.

| Profile               | Resolution / samples | First frame | Warm mean (2 frames) | All-frame mean | Job wall time |
| --------------------- | -------------------- | ----------- | -------------------- | -------------- | ------------- |
| EEVEE still           | 960×540 / 16         | 13.280 s    | 0.124 s              | 4.509 s        | 14.047 s      |
| Cycles still          | 960×540 / 16         | 1.158 s     | 0.267 s              | 0.564 s        | 2.319 s       |
| Cycles motion preview | 854×480 / 16         | 1.103 s     | 0.212 s              | 0.509 s        | 2.119 s       |
| Cycles final          | 1920×1080 / 64       | 4.266 s     | 3.392 s              | 3.684 s        | 11.643 s      |

Frame timings include synchronous rendering and PNG save. Job wall time includes
container/Blender startup, template loading and all three frames. The EEVEE first
frame includes substantial initialization; quoting only its warm time would hide
the cost of short-lived thumbnail jobs. This is a small sample, with no confidence
interval or production quality target. Peak GPU memory, full shots, encoding,
transfer time, interrupted jobs and rented GPUs were not measured.

Initial OptiX renders reached the GPU but failed when creating the denoiser.
Read-only mounting the installed driver's `/usr/share/nvidia/nvoptix.bin` fixed
denoising. CPU fallback was not enabled. Failed exploratory reports/logs remain
in ignored local artifacts; the result linked above uses the corrected mounts.

**Engine decision:** retain Cycles/OptiX for refractive hero shots. EEVEE is locally
headless-capable and much faster warm, but needs its own visual acceptance before
being used for a template. Do not infer another driver's compatibility from this
host. The runtime package list is inside the image; OS packages are not pinned
to a snapshot, so the measured image ID is part of the environment evidence.

## CLI order and remaining gate

The pinned binary's `--help` confirms arguments execute in order. The successful
commands apply background/factory/autoexec/error flags, load the trusted `.blend`,
then run `/kit/entry.py`, followed by `-- --job ...`. The entry checks the loaded
template marker before applying quality settings, so scene loading cannot erase
those settings. Actual ordered arguments are retained per job in the JSON report.

1.10.1, 1.10.2, 1.10.3 and 1.10.5 are verified locally. 1.10.4 stays open because
only the local GPU was measured. Architecture §10 now records these measurements
separately from the unvalidated rented-GPU cost scenarios. No cloud billing or
turnaround estimate is validated by these local frame times.

Validation: `make blender-spike-build` produced the checksum-verified official
Blender image; `make blender-spike` produced the twelve validated GPU PNGs.
`make check` passed 14 JavaScript tests and 133 Python tests (4 integration tests
skipped). All four spike Python files also passed explicit Ruff lint/format checks,
since they are outside the root Python check include paths. The Cycles final
sample was visually inspected; that is not a scientific or production QA sign-off.
