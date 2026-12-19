"""Benchmark a trusted Blender template on this host's GPU without provider setup."""

import hashlib
import json
import os
import platform
import re
import statistics
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image, ImageStat

ROOT = Path(__file__).resolve().parent
IMAGE = "menumotion-blender-s1-s2:local"


def output(command):
    return subprocess.check_output(command, text=True).strip()


def gpu_mounts():
    """Expose only local NVIDIA driver libraries and GPU devices, all explicitly."""
    command = []
    libraries = {}
    for line in output(["/usr/sbin/ldconfig", "-p"]).splitlines():
        match = re.match(r"\s*(\S+).*=> (\S+)$", line)
        if not match:
            continue
        name, source = match.groups()
        if name.startswith(
            ("libcuda.so", "libnvoptix.so", "libnvidia-", "libGLX_nvidia", "libEGL_nvidia")
        ):
            libraries.setdefault(name, str(Path(source).resolve()))
    if "libcuda.so.1" not in libraries or "libnvoptix.so.1" not in libraries:
        raise RuntimeError("NVIDIA CUDA/OptiX driver libraries are required")
    for name, source in sorted(libraries.items()):
        command.extend(["--mount", f"type=bind,src={source},dst=/opt/nvidia/{name},readonly"])
    vendor = Path("/usr/share/glvnd/egl_vendor.d/10_nvidia.json")
    if vendor.exists():
        command.extend(
            ["--mount", f"type=bind,src={vendor},dst=/opt/nvidia/10_nvidia.json,readonly"]
        )
    denoiser_data = Path("/usr/share/nvidia/nvoptix.bin")
    if denoiser_data.exists():
        command.extend(
            [
                "--mount",
                f"type=bind,src={denoiser_data},dst={denoiser_data},readonly",
            ]
        )
    devices = [p for p in Path("/dev").glob("nvidia*") if p.is_char_device()]
    devices.extend(p for p in Path("/dev/dri").glob("renderD*") if p.is_char_device())
    for device in sorted(devices):
        command.extend(["--device", str(device)])
    for group in sorted({p.stat().st_gid for p in devices}):
        command.extend(["--group-add", str(group)])
    return command, libraries, [str(device) for device in devices]


def main():
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    artifacts = ROOT / "artifacts" / stamp
    for directory in ("build", "renders", "jobs", "logs"):
        (artifacts / directory).mkdir(parents=True)
    pins = json.loads((ROOT / "pins.json").read_text())
    report = {
        "timestamp": stamp,
        "status": "failed",
        "task_1_10": "partial",
        "platform": platform.platform(),
        "pins": pins,
        "rented_24gb": "deferred: local development only; no provider setup or paid calls",
        "jobs": [],
        "container_policy": {
            "runtime": "runc",
            "network": "none",
            "read_only_root": True,
            "capabilities": "ALL dropped",
            "no_new_privileges": True,
            "memory": "8g",
            "cpus": 8,
            "pids": 512,
            "tmpfs": "2g",
            "display": "none",
            "host_configuration_changes": False,
        },
    }
    try:
        report["host_gpu"] = output(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.total,memory.free",
                "--format=csv",
            ]
        )
        report["image_id"] = output(["docker", "image", "inspect", IMAGE, "--format", "{{.Id}}"])
        passthrough, libraries, devices = gpu_mounts()
        report["driver_libraries"] = libraries
        report["optix_denoiser_data"] = (
            "/usr/share/nvidia/nvoptix.bin"
            if Path("/usr/share/nvidia/nvoptix.bin").exists()
            else None
        )
        report["device_nodes"] = devices
        expected_gpu = report["host_gpu"].splitlines()[1].split(",")[0].strip()
        report["expected_gpu"] = expected_gpu

        def run_job(name, kind, engine=None, tier=None):
            job = {
                "name": name,
                "kind": kind,
                "engine": engine,
                "tier": tier,
                "frames": [1, 16, 31],
                "expected_gpu": expected_gpu,
            }
            (artifacts / "jobs" / f"{name}.json").write_text(json.dumps(job))
            container = f"menumotion-s1s2-{stamp.lower()}-{name.replace('_', '-')}"
            destination = artifacts / ("build" if kind == "build" else "renders")
            command = [
                "docker",
                "run",
                "--rm",
                "--name",
                container,
                "--runtime",
                "runc",
                "--network",
                "none",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--user",
                f"{os.getuid()}:{os.getgid()}",
                "--memory",
                "8g",
                "--cpus",
                "8",
                "--pids-limit",
                "512",
                "--shm-size",
                "512m",
                "--ulimit",
                "core=0",
                "--tmpfs",
                "/tmp:rw,nosuid,nodev,size=2g,mode=1777",
                "--mount",
                f"type=bind,src={ROOT},dst=/kit,readonly",
                "--mount",
                f"type=bind,src={artifacts / 'jobs'},dst=/jobs,readonly",
                "--mount",
                f"type=bind,src={destination},dst=/out",
                *passthrough,
            ]
            if kind == "render":
                command.extend(
                    ["--mount", f"type=bind,src={artifacts / 'build'},dst=/input,readonly"]
                )
            command.extend(
                [
                    IMAGE,
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--python-exit-code",
                    "1",
                ]
            )
            if kind == "render":
                command.append("/input/template.blend")
            command.extend(["--python", "/kit/entry.py", "--", "--job", f"/jobs/{name}.json"])
            record = {
                "name": name,
                "status": "failed",
                "blender_command": ["blender", *command[command.index(IMAGE) + 1 :]],
                "log": str((artifacts / "logs" / f"{name}.log").relative_to(ROOT)),
            }
            report["jobs"].append(record)
            print(f"Starting {name}", flush=True)
            began = time.perf_counter()
            with (artifacts / "logs" / f"{name}.log").open("w") as log:
                try:
                    completed = subprocess.run(
                        command, stdout=log, stderr=subprocess.STDOUT, timeout=600, check=False
                    )
                    record["exit_code"] = completed.returncode
                except subprocess.TimeoutExpired:
                    subprocess.run(
                        ["docker", "rm", "--force", container],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        check=False,
                    )
                    record["error"] = "600-second job timeout"
                    return record
            record["wall_seconds"] = time.perf_counter() - began
            if record["exit_code"] != 0:
                record["error"] = "Blender/container failed; see log"
                print(f"{name}: failed", flush=True)
                return record
            if kind == "render":
                rendered = json.loads((destination / f"{name}.json").read_text())
                if rendered["blender_version"].split()[0] != pins["blender_version"]:
                    raise RuntimeError("Unexpected Blender version")
                for frame in rendered["frames"]:
                    png = destination / frame["file"]
                    with Image.open(png) as image:
                        expected = (rendered["profile"]["width"], rendered["profile"]["height"])
                        if image.size != expected:
                            raise RuntimeError("Unexpected output dimensions")
                        rgb = image.convert("RGB")
                        stats = ImageStat.Stat(rgb)
                        if max(stats.mean) < 2 or max(stats.var) < 1:
                            raise RuntimeError("Black or nearly uniform render")
                    frame["png_sha256"] = hashlib.sha256(png.read_bytes()).hexdigest()
                record["render"] = rendered
                record["mean_seconds_per_frame"] = statistics.mean(
                    frame["seconds"] for frame in rendered["frames"]
                )
                record["warm_mean_seconds_per_frame"] = statistics.mean(
                    frame["seconds"] for frame in rendered["frames"][1:]
                )
            else:
                template = destination / "template.blend"
                if not template.is_file():
                    raise RuntimeError("Template build did not produce a blend file")
                record["blend_sha256"] = hashlib.sha256(template.read_bytes()).hexdigest()
            record["status"] = "passed"
            print(f"{name}: passed ({record['wall_seconds']:.2f}s wall)", flush=True)
            return record

        if run_job("build", "build")["status"] != "passed":
            raise RuntimeError("Trusted template build failed")
        run_job("eevee_still", "render", "BLENDER_EEVEE_NEXT", "still")
        for tier in ("still", "motion_preview", "final"):
            run_job(f"cycles_{tier}", "render", "CYCLES", tier)
        cycles = [job for job in report["jobs"] if job["name"].startswith("cycles_")]
        if not all(job["status"] == "passed" for job in cycles):
            raise RuntimeError("One or more local Cycles/OptiX profiles failed")
        report["status"] = "local_cycles_passed"
        report["engine_choice"] = (
            "CYCLES/OPTIX for refractive hero shots; EEVEE is conditional on its GPU probe"
        )
    except Exception as error:
        report["error"] = str(error)
    finally:
        results = ROOT / "results"
        results.mkdir(exist_ok=True)
        destination = results / f"{stamp}.json"
        destination.write_text(json.dumps(report, indent=2) + "\n")
        print(destination, flush=True)
    return 0 if report["status"] == "local_cycles_passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
