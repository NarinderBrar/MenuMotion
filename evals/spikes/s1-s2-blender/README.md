# S1/S2 — local Blender feasibility and timing

Task 1.10 benchmarks a **synthetic illustration**, not a scientific simulation:
a hollow refractive tube, fluid, brass rims, Janus sphere, target ring and seeded
bubbles. Bubble positions are functions of absolute time, not integrated physics.
The scene is trusted repository code. User-supplied `.blend` files are not accepted.

## Run locally

On the recorded Linux x86_64 NVIDIA workstation, with Docker and Python:

```sh
make blender-spike-build
make blender-spike
```

The first command downloads the official Blender 4.5.15 LTS archive into ignored
`.cache/blender/`, verifies its pinned SHA-256 and builds `menumotion-blender-s1-s2:local`.
The Dockerfile verifies the archive again. The official release/checksum URLs and
base-image digest are recorded in [pins.json](pins.json). Ubuntu render libraries
are installed inside the image only; resolved versions are retained at
`/opt/package-versions.txt`. Ubuntu packages are not snapshot-pinned; the measured
image ID identifies the actual tested build. No Blender binary is installed on
the host. Downloads and image building require network access; renders do not.

The second command uses pinned Pillow 13.0.0 to validate PNG outputs. It inspects
the local GPU and driver libraries, creates a trusted `.blend`, probes native
headless EEVEE and renders three quality tiers with Cycles/OptiX. Render logs,
jobs, `.blend` and PNGs remain under ignored `artifacts/<timestamp>/`. Compact
`results/<timestamp>.json` files retain settings, selected devices, hashes,
per-frame timings, startup-inclusive wall times and failures. No cloud accounts,
GPU providers, AI services or paid APIs are configured or called.

## Local GPU container boundary

This host has no NVIDIA Container Toolkit runtime registered. The runner uses
explicit device passthrough and read-only mounts of **only** the installed NVIDIA
driver libraries, EGL vendor descriptor and OptiX denoiser data (`nvoptix.bin`). It does not install drivers, edit
Docker configuration, mount host display sockets, or expose the Docker socket
inside the render container.

Each render runs as the invoking non-root UID/GID, under `runc`, with no network,
a read-only root and template/code/job inputs, all capabilities dropped,
`no-new-privileges`, an 8 GiB RAM cap, 8 CPU quota, 512 PID cap, 512 MiB shared
memory and a 2 GiB temporary filesystem. Only that run's output directory is
writable persistently. These GPU containers do not use gVisor and do not establish
a boundary for untrusted code or multi-tenant GPU workloads.

Cycles must enumerate and enable the expected OptiX device; CPU devices are
disabled. EEVEE must report the expected NVIDIA renderer to count as a GPU pass.
There is no display server, Xvfb, host X socket or `DISPLAY` variable supplied.
A software-rendered EEVEE frame does not establish headless GPU support.

## Measurements and command order

| Tier                 | Resolution | Samples | Target playback FPS |
| -------------------- | ---------- | ------- | ------------------- |
| Representative still | 960×540    | 16      | 30                  |
| Motion preview       | 854×480    | 16      | 12                  |
| Final                | 1920×1080  | 64      | 30                  |

Cycles uses OptiX denoising, fixed samples, seed 42 and AgX color management.
All tiers sample the same absolute times 0, 0.5 and 1 seconds (reference frame
labels 1, 16, 31). The preview's target playback FPS is metadata; this sparse
benchmark does not encode a video or measure an entire shot. The animatic reuses
stills and has no independent render tier. EEVEE is probed at the still tier.

Per-frame seconds wrap synchronous render **and PNG save**, including first-frame
initialization. The warm mean excludes the first frame and averages only two
remaining samples. Overall job wall time additionally includes Docker/Blender
startup and scene loading. Output dimensions and image variation are validated;
black or nearly uniform images fail. Peak GPU memory is not measured. Successful
frames demonstrate fit for this template, not arbitrary scenes on a 6 GB GPU.

The runner records and executes this argument order:

```sh
blender --background --factory-startup --disable-autoexec \
  --python-exit-code 1 /input/template.blend \
  --python /kit/entry.py -- --job /jobs/cycles_final.json
```

The entry point verifies that the loaded file contains the expected template
marker, then applies settings and renders. Exceptions return a nonzero exit code;
jobs time out after 600 seconds and the runner removes its own timed-out container.
The overall command fails if template creation or any Cycles tier fails. An EEVEE
failure is recorded separately so the spike can retain a Cycles-only decision.

The rented 24 GB comparison is **deferred under the local-only constraint**;
Task 1.10 cannot be marked fully complete from this workstation's results.
See [verified findings and engine choice](results/findings.md). Task 1.8's actual
Safari gate remains independently open.
