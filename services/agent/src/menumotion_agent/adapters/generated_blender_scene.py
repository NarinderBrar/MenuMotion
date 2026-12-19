"""Blender harness for generated geometry code; it owns render settings and frame output."""

import json
import math
import platform
import random
import sys
from pathlib import Path
from typing import Any


def colour(value: str) -> tuple[float, float, float, float]:
    """Convert any valid RGB hex colour, independently of the suggested palette."""
    if not isinstance(value, str) or len(value) != 7 or value[0] != "#":
        raise ValueError("Use a valid #rrggbb colour")
    red, green, blue = (int(value[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return (red, green, blue, 1.0)


def cycles_device(bpy: Any, scene: Any) -> str:
    """CPU in the sandbox. In local host mode (MENUMOTION_BLENDER_DEVICE=GPU, token plan
    Step 6) Cycles uses OptiX, else CUDA, when a GPU is present; the report says which."""
    import os

    scene.cycles.device = "CPU"
    if os.environ.get("MENUMOTION_BLENDER_DEVICE", "CPU").upper() != "GPU":
        return "cpu"
    try:
        preferences = bpy.context.preferences.addons["cycles"].preferences
    except (KeyError, AttributeError):
        return "cpu"
    for backend in ("OPTIX", "CUDA"):
        try:
            preferences.compute_device_type = backend
            preferences.get_devices()
        except (TypeError, ValueError, AttributeError):
            continue
        devices = [d for d in preferences.devices if d.type == backend]
        if devices:
            for device in preferences.devices:
                device.use = device.type == backend
            scene.cycles.device = "GPU"
            return backend.lower()
    return "cpu"


def load_assets(bpy: Any, scene: Any, spec: dict[str, Any], inputs: Path) -> Any:
    """Import each declared asset GLB once into a hidden library collection and return
    asset(id), which places a new instance: an empty root whose children share the
    library meshes. Only staged files whose digests the adapter verified are read."""
    import hashlib

    library: dict[str, list[Any]] = {}
    for instance in spec["params"].get("assets", []):
        path = inputs / instance["glb"]["name"]
        raw = path.read_bytes()
        if "sha256:" + hashlib.sha256(raw).hexdigest() != instance["glb"]["sha256"]:
            raise ValueError("Asset file differs from its declared digest")
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(path))
        imported = [obj for obj in bpy.data.objects if obj not in before]
        parts = {obj.name: obj for obj in imported if obj.type == "MESH"}
        if set(instance["parts"]) - set(parts):
            raise ValueError("Asset is missing declared parts")
        holder = bpy.data.collections.new("asset-library-" + instance["asset_id"])
        scene.collection.children.link(holder)
        for obj in imported:
            for owner in list(obj.users_collection):
                owner.objects.unlink(obj)
            holder.objects.link(obj)
        holder.hide_render = True
        holder.hide_viewport = True
        library[instance["asset_id"]] = [parts[name] for name in instance["parts"]]

    def asset(asset_id: str) -> Any:
        if asset_id not in library:
            raise ValueError("Asset is not attached to this scene")
        root = bpy.data.objects.new(asset_id, None)
        scene.collection.objects.link(root)
        for source in library[asset_id]:
            copy = source.copy()  # Shares mesh data: the asset geometry stays identical.
            scene.collection.objects.link(copy)
            copy.parent = root
        return root

    return asset


def main() -> None:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]

    request_path, output_path, source_path = sys.argv[sys.argv.index("--") + 1 :]
    request = json.loads(Path(request_path).read_text())
    spec, output = request["spec"], Path(output_path)
    params = spec["params"]
    realistic = params.get("render_style", "shaded") == "realistic"

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES" if realistic else "BLENDER_WORKBENCH"
    shading = scene.display.shading
    shading.light = "STUDIO"
    shading.color_type = "MATERIAL"
    shading.show_shadows = True
    shading.show_cavity = True
    device = cycles_device(bpy, scene) if realistic else "cpu"
    scene.cycles.samples = 24 if spec["quality"] == "final" else 8
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.04 if spec["quality"] == "final" else 0.1
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.transmission_bounces = 2
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = False
    scene.render.resolution_x, scene.render.resolution_y = spec["resolution"]
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.image_settings.compression = 65
    scene.render.film_transparent = False
    background = params["style"]["background"]
    rgb = tuple(int(background[i : i + 2], 16) / 255 for i in (1, 3, 5))
    scene.world.color = rgb
    shading.background_type = "WORLD"
    if scene.world.use_nodes:
        scene.world.node_tree.nodes["Background"].inputs[0].default_value = (*rgb, 1)
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"

    instance_asset = load_assets(bpy, scene, spec, Path(request_path).parent)
    seeded = random.Random(spec["seed"])
    namespace: dict[str, Any] = {
        "__builtins__": {},
        "range": range,
        "enumerate": enumerate,
        "zip": zip,
        "list": list,
        "tuple": tuple,
        "dict": dict,
        "set": set,
        "len": len,
        "sum": sum,
        "min": min,
        "max": max,
        "abs": abs,
        "round": round,
        "float": float,
        "int": int,
        "str": str,
        "sorted": sorted,
        "math": math,
        "Vector": Vector,
        "random": seeded,
        "colour": colour,
        "asset": instance_asset,
    }
    exec(compile(Path(source_path).read_text(), "generated_blender_scene.py", "exec"), namespace)
    build = namespace.get("build_scene")
    if not callable(build):
        raise ValueError("Generated scene has no build_scene function")
    build(bpy, scene)
    if scene.camera is None:
        raise ValueError("Generated scene did not assign a camera")
    if scene.render.engine != ("CYCLES" if realistic else "BLENDER_WORKBENCH"):
        raise ValueError("Generated scene changed the render engine")
    if list(spec["resolution"]) != [scene.render.resolution_x, scene.render.resolution_y]:
        raise ValueError("Generated scene changed the resolution")
    if not realistic:
        # Workbench shows material.diffuse_color, so carry node base colours across
        # when the generated code only set the Principled BSDF input.
        for mat in bpy.data.materials:
            bsdf = mat.node_tree.nodes.get("Principled BSDF") if mat.use_nodes else None
            if bsdf is not None and tuple(mat.diffuse_color) == (0.8, 0.8, 0.8, 1.0):
                mat.diffuse_color = tuple(bsdf.inputs["Base Color"].default_value)
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    timeline_end = round(params["duration_s"] * 30) + 1
    scene.render.fps = 30
    scene.frame_start, scene.frame_end = 1, timeline_end

    for frame in range(request["start_frame"], request["end_frame"]):
        if spec["quality"] == "still":
            position = 0.5
        elif spec["quality"] == "storyboard":
            # Middle of each equal window: one frame per ~5 s of the scene.
            position = (frame + 0.5) / spec["timing"]["frames"]
        else:
            position = frame / max(1, spec["timing"]["frames"] - 1)
        scene.frame_set(1 + round(position * (timeline_end - 1)))
        scene.render.filepath = str(output / f"frame-{frame:06}.png")
        bpy.ops.render.render(write_still=True)
    (output / "blender.json").write_text(
        json.dumps(
            {
                "blender": bpy.app.version_string,
                "python": platform.python_version(),
                "backend": f"cycles-{device}" if realistic else "workbench",
                "samples": str(scene.cycles.samples) if realistic else "0",
                "code_hash": params["code_hash"],
                "render_style": params.get("render_style", "shaded"),
                "geometry_objects": str(len(bpy.data.objects)),
                "materials": str(len(bpy.data.materials)),
            }
        )
    )


if __name__ == "__main__":
    main()
