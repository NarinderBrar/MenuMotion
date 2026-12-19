"""Blender LTS entry point; evaluated inside Blender's bundled Python only."""

import json
import math
import sys
from pathlib import Path
from typing import Any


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


def main() -> None:
    import bpy  # type: ignore[import-not-found]
    from mathutils import Vector  # type: ignore[import-not-found]

    request_path, output_path = sys.argv[sys.argv.index("--") + 1 :]
    request = json.loads(Path(request_path).read_text())
    spec, output = request["spec"], Path(output_path)
    params = spec["params"]
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    scene = bpy.context.scene
    # "shaded" (default) is Blender Workbench: flat studio lighting in each material's
    # colour, about a second per frame on CPU. "realistic" is the Cycles path below.
    realistic = params.get("render_style", "shaded") == "realistic"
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
    scene.world.color = (0.14, 0.16, 0.20)
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"

    def material(
        name: str,
        color: tuple[float, float, float],
        metallic: float = 0.0,
        roughness: float = 0.3,
        transmission: float = 0.0,
    ) -> Any:
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (*color, 1)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (*color, 1)
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Transmission Weight"].default_value = transmission
        bsdf.inputs["IOR"].default_value = 1.33
        return mat

    titanium = material("Titanium outer shell", (0.40, 0.52, 0.62), 0.85, 0.22)
    iron = material("Iron magnetic layer", (0.12, 0.22, 0.30), 0.8, 0.28)
    platinum = material("Platinum catalyst", (0.76, 0.77, 0.72), 0.92, 0.18)
    cargo_mat = material("Cargo polymer", (0.95, 0.39, 0.08), 0.06, 0.22)
    bubble_mat = material("Oxygen bubble illustration", (0.64, 0.91, 0.98), 0.0, 0.08, 0.82)
    floor_mat = material("Studio floor", (0.10, 0.14, 0.20), 0.12, 0.55)
    field_mat = material("Magnetic field guide", (0.05, 0.65, 0.80), 0.35, 0.3)

    hero = bpy.data.objects.new("Scientific object", None)
    scene.collection.objects.link(hero)

    def tube(name: str, radius: float, thickness: float, length: float, mat: Any) -> None:
        vertices: list[tuple[float, float, float]] = []
        faces: list[tuple[int, int, int, int]] = []
        n = 96
        cut = params.get("view", "cutaway") == "cutaway" and radius > 0.54
        cut_start, cut_end = (48, 78) if radius > 0.60 else (54, 72)
        for z, r in (
            (-length / 2, radius),
            (length / 2, radius),
            (-length / 2, radius - thickness),
            (length / 2, radius - thickness),
        ):
            vertices.extend(
                (r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z)
                for i in range(n)
            )
        for a, b in ((0, n), (2 * n, 3 * n), (0, 2 * n), (n, 3 * n)):
            for i in range(n):
                if cut and cut_start <= i < cut_end:
                    continue
                j = (i + 1) % n
                face = (a + i, a + j, b + j, b + i)
                faces.append(
                    (face[3], face[2], face[1], face[0])
                    if a == 2 * n or (a, b) == (0, 2 * n)
                    else face
                )
        if cut:
            i, j = cut_start, cut_end
            faces.extend([(i, 2 * n + i, 3 * n + i, n + i), (j, n + j, 3 * n + j, 2 * n + j)])
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(vertices, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(obj)
        obj.data.materials.append(mat)
        obj.parent = hero
        obj.rotation_euler[1] = math.pi / 2
        for poly in mesh.polygons:
            poly.use_smooth = abs(poly.normal.z) < 0.9
        bevel = obj.modifiers.new("Machined edges", "BEVEL")
        bevel.width = 0.025
        bevel.segments = 3

    def sphere(
        name: str,
        location: tuple[float, float, float],
        radius: float,
        mat: Any,
        parent: Any = None,
    ) -> Any:
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=32, ring_count=16, radius=radius, location=location
        )
        obj = bpy.context.object
        obj.name = name
        obj.data.materials.append(mat)
        for poly in obj.data.polygons:
            poly.use_smooth = True
        obj.parent = parent
        return obj

    if params["object"] == "tube_motor":
        tube("Ti outer layer", 0.63, 0.045, 3.2, titanium)
        tube("Fe magnetic layer", 0.58, 0.04, 3.22, iron)
        tube("Pt inner catalyst", 0.535, 0.045, 3.24, platinum)
    else:
        obj = sphere("Janus sphere", (0, 0, 0), 1.0, titanium, hero)
        obj.data.materials.append(platinum)
        for poly in obj.data.polygons:
            poly.material_index = int(poly.center.z < 0)

    cargo = []
    for i in range(params.get("cargo_count", 0)):
        angle = i * 2.399963
        cargo.append(
            sphere(
                f"Cargo {i + 1}",
                (2.8 + 0.22 * (i % 3), 0.55 * math.cos(angle), 0.55 * math.sin(angle)),
                0.14,
                cargo_mat,
            )
        )
    bubbles = []
    for i in range(round(params.get("bubbles", 0) * 12)):
        bubbles.append(
            sphere(f"Oxygen bubble {i + 1}", (-2, 0, 0), 0.12 + 0.03 * (i % 3), bubble_mat)
        )

    # Three illuminated guide curves provide spatial reference for field steering.
    if params.get("action") == "field_steering":
        for offset in (-1, 0, 1):
            curve = bpy.data.curves.new("Field line", "CURVE")
            curve.dimensions = "3D"
            curve.bevel_depth = 0.015
            spline = curve.splines.new("POLY")
            spline.points.add(47)
            for i, p in enumerate(spline.points):
                t = 2 * math.pi * i / 47
                p.co = (3.5 * math.cos(t), 1.8 * math.sin(t), offset * 0.9, 1)
            obj = bpy.data.objects.new("Illustrative magnetic field", curve)
            scene.collection.objects.link(obj)
            curve.materials.append(field_mat)

    bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, -1.05))
    bpy.context.object.data.materials.append(floor_mat)
    for name, location, power, size in (
        ("Large soft key", (1, -4, 7), 1300, 5),
        ("Cool fill", (-4, -1, 3), 700, 4),
        ("Rim separation", (1, 5, 5), 1700, 3),
    ):
        light = bpy.data.lights.new(name, "AREA")
        light.energy, light.size = power, size
        obj = bpy.data.objects.new(name, light)
        scene.collection.objects.link(obj)
        obj.location = location
        obj.rotation_euler = (Vector((0, 0, 0)) - obj.location).to_track_quat("-Z", "Y").to_euler()
    camera_data = bpy.data.cameras.new("Scientific camera")
    camera = bpy.data.objects.new("Scientific camera", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera_data.lens = 48
    total = spec["timing"]["frames"]
    for frame in range(request["start_frame"], request["end_frame"]):
        t = 0.5 if spec["quality"] == "still" else frame / max(1, total - 1)
        eased = t * t * (3 - 2 * t)
        mode = params.get("camera", "orbit")
        angle = -math.pi / 2 + 0.5 + (eased * 1.25 if mode == "orbit" else 0)
        radius = 10.5 - (2.5 * eased if mode == "dolly_in" else 0)
        camera.location = (radius * math.cos(angle), radius * math.sin(angle), 4.2)
        camera.rotation_euler = (
            (Vector((0, 0, 0)) - camera.location).to_track_quat("-Z", "Y").to_euler()
        )
        action = params.get("action", "cargo_transport")
        travel = 2 * eased - 1 if action in {"propulsion", "cargo_transport"} else 0
        hero.location.x = travel
        hero.rotation_euler.z = (
            0.7 * math.sin(t * math.pi * 2)
            if action == "field_steering"
            else 2 * math.pi * eased
            if action == "orbit"
            else 0
        )
        for i, obj in enumerate(cargo):
            angle = i * 2.399963
            phase = (
                min(1, eased * 3)
                if action == "cargo_transport"
                else (math.sin(t * math.pi) ** 2 if action == "pickup_release" else 0)
            )
            x = (2.9 - 1.3 * phase) + 0.18 * (i % 3)
            obj.location = (
                x + travel,
                0.5 * math.cos(angle) * (1 - 0.6 * phase),
                0.45 * math.sin(angle) * (1 - 0.6 * phase),
            )
        for i, obj in enumerate(bubbles):
            phase = (t * 3 + i / max(1, len(bubbles))) % 1
            obj.location = (
                -1.7 - 3.1 * phase + travel,
                0.15 * math.sin(i * 2.4 + phase * 2),
                0.12 + 0.7 * phase,
            )
            obj.scale = (0.5 + phase,) * 3
        scene.render.filepath = str(output / f"frame-{frame:06}.png")
        bpy.ops.render.render(write_still=True)
    (output / "blender.json").write_text(
        json.dumps(
            {
                "blender": bpy.app.version_string,
                "backend": f"cycles-{device}" if realistic else "workbench",
                "denoiser": "OpenImageDenoise" if realistic else "none",
                "samples": str(scene.cycles.samples) if realistic else "0",
                "geometry_objects": str(len(bpy.data.objects)),
                "materials": str(len(bpy.data.materials)),
            }
        )
    )


if __name__ == "__main__":
    main()
