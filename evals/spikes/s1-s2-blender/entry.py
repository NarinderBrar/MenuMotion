"""Trusted Blender entry point; invoked after template.blend in CLI order."""

import argparse
import json
import sys
import time
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scene import build_scene, place_bubbles  # noqa: E402

PROFILES = {
    "still": {"width": 960, "height": 540, "samples": 16, "fps": 30},
    "motion_preview": {"width": 854, "height": 480, "samples": 16, "fps": 12},
    "final": {"width": 1920, "height": 1080, "samples": 64, "fps": 30},
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    job = json.loads(Path(args.job).read_text())
    output = Path("/out")
    if job["kind"] == "build":
        build_scene()
        bpy.ops.wm.save_as_mainfile(filepath=str(output / "template.blend"))
        return
    if job["kind"] != "render" or job["tier"] not in PROFILES:
        raise ValueError("Unsupported benchmark job")
    if job["engine"] not in ("CYCLES", "BLENDER_EEVEE_NEXT"):
        raise ValueError("Unsupported benchmark engine")
    if job["frames"] != [1, 16, 31]:
        raise ValueError("Benchmark requires exactly three bounded sample frames")
    scene = bpy.context.scene
    if scene.get("template") != "synthetic-tube-and-bubbles@1":
        raise ValueError("Expected trusted spike template was not loaded before entry.py")
    profile = PROFILES[job["tier"]]
    scene.render.engine = job["engine"]
    scene.render.resolution_x = profile["width"]
    scene.render.resolution_y = profile["height"]
    scene.render.resolution_percentage = 100
    scene.render.fps = profile["fps"]
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 8
    scene.render.use_persistent_data = True
    devices = []
    if job["engine"] == "CYCLES":
        preferences = bpy.context.preferences.addons["cycles"].preferences
        preferences.compute_device_type = "OPTIX"
        preferences.get_devices()
        for device in preferences.devices:
            device.use = device.type == "OPTIX" and job["expected_gpu"] in device.name
            devices.append({"name": device.name, "type": device.type, "use": bool(device.use)})
        if not any(device["use"] for device in devices):
            raise RuntimeError("Expected OptiX GPU unavailable; refusing CPU fallback")
        scene.cycles.device = "GPU"
        scene.cycles.samples = profile["samples"]
        scene.cycles.use_adaptive_sampling = False
        scene.cycles.use_denoising = True
        scene.cycles.denoiser = "OPTIX"
        scene.cycles.seed = 42
    else:
        scene.eevee.taa_render_samples = profile["samples"]
    report = {
        "blender_version": bpy.app.version_string,
        "build_hash": bpy.app.build_hash.decode(),
        "engine": job["engine"],
        "tier": job["tier"],
        "profile": profile,
        "devices": devices,
        "seed": 42,
        "color_management": "AgX",
        "denoising": "OPTIX" if job["engine"] == "CYCLES" else "engine-default",
        "frames": [],
    }
    for index, frame in enumerate(job["frames"]):
        scene.frame_set(frame)
        # Sample identical absolute times across quality tiers; this is not video encoding.
        place_bubbles((frame - 1) / 30)
        scene.render.filepath = str(output / f"{job['name']}-{frame:04}.png")
        started = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        report["frames"].append(
            {
                "frame": frame,
                "seconds": time.perf_counter() - started,
                "first_in_process": index == 0,
                "file": Path(scene.render.filepath).name,
            }
        )
    if job["engine"] == "BLENDER_EEVEE_NEXT":
        import gpu

        report["graphics"] = {
            "renderer": gpu.platform.renderer_get(),
            "vendor": gpu.platform.vendor_get(),
            "version": gpu.platform.version_get(),
            "backend": gpu.platform.backend_type_get(),
        }
        if job["expected_gpu"] not in report["graphics"]["renderer"]:
            raise RuntimeError("EEVEE did not use the expected GPU")
    (output / f"{job['name']}.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
