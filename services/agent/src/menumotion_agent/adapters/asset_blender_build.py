"""Blender harness that builds one reusable asset, exports it and inspects the export.

Plan Phase 7. Adapted from 3DCodeFactory (Apache-2.0, revision a4e50136): P08-A
(editable construction with retained deliverables), P09 (camera-only inspection
views of an immutable artifact) and P11 (measure live scene state, not source names).
MenuMotion's version is deterministic: no agent turns, no judge, bounded views.

The build runs checked `build_asset(bpy)` code (or converts supplied coordinates),
keeps only the declared part meshes, and exports one GLB. The scene is then reset
and the GLB is imported fresh, so every measurement and view describes the exported
file itself, never the builder's in-memory state.
"""

import hashlib
import json
import math
import platform
import random
import sys
from pathlib import Path
from typing import Any

VIEW_SIZE = (480, 270)
AXES = {"x": 0, "y": 1, "z": 2}


def colour(value: str) -> tuple[float, float, float, float]:
    if not isinstance(value, str) or len(value) != 7 or value[0] != "#":
        raise ValueError("Use a valid #rrggbb colour")
    red, green, blue = (int(value[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return (red, green, blue, 1.0)


def reset(bpy: Any) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def run_builder(bpy: Any, source: str, seed: int) -> None:
    from mathutils import Vector  # type: ignore[import-not-found]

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
        "random": random.Random(seed),
        "colour": colour,
    }
    exec(compile(source, "asset_builder.py", "exec"), namespace)
    build = namespace.get("build_asset")
    if not callable(build):
        raise ValueError("Asset builder has no build_asset function")
    build(bpy)


ELEMENT_COLOURS = {"H": "#f2f2f2", "C": "#404040", "N": "#3050f8", "O": "#ff0d0d", "S": "#ffff30"}
ELEMENT_RADII = {"H": 0.31, "C": 0.76, "N": 0.71, "O": 0.66, "S": 1.05}


def convert_atoms(bpy: Any, build: dict[str, Any]) -> None:
    """Deterministic coordinates-to-mesh conversion; positions and bonds are copied
    from the request, never invented. One part per element, plus `bonds` if declared."""
    import bmesh  # type: ignore[import-not-found]
    from mathutils import Matrix, Vector

    parts = {part["name"]: part for part in build["asset"]["parts"]}
    by_element: dict[str, list[dict[str, Any]]] = {}
    for atom in build["atoms"]:
        by_element.setdefault(atom["element"], []).append(atom)
    for element, atoms in sorted(by_element.items()):
        name = element.lower()
        if name not in parts:
            continue
        mesh = bpy.data.meshes.new(name)
        bm = bmesh.new()
        # Coordinates arrive in nanometres; covalent radii are tabulated in angstroms.
        radius = 0.035 * ELEMENT_RADII.get(element, 0.8)
        for atom in atoms:
            matrix = Matrix.Translation(Vector((atom["x"], atom["y"], atom["z"])))
            bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=radius, matrix=matrix)
        bm.to_mesh(mesh)
        bm.free()
        material = bpy.data.materials.new(parts[name]["material"])
        material.diffuse_color = colour(ELEMENT_COLOURS.get(element, "#ff1493"))
        mesh.materials.append(material)
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
    if "bonds" in parts and build["bonds"]:
        mesh = bpy.data.meshes.new("bonds")
        bm = bmesh.new()
        for first, second in build["bonds"]:
            a, b = build["atoms"][first], build["atoms"][second]
            start, end = Vector((a["x"], a["y"], a["z"])), Vector((b["x"], b["y"], b["z"]))
            direction = end - start
            if direction.length == 0:
                continue
            rotation = direction.to_track_quat("Z", "Y").to_matrix().to_4x4()
            matrix = Matrix.Translation((start + end) / 2) @ rotation
            bmesh.ops.create_cone(
                bm,
                cap_ends=True,
                segments=8,
                radius1=0.008,
                radius2=0.008,
                depth=direction.length,
                matrix=matrix,
            )
        bm.to_mesh(mesh)
        bm.free()
        material = bpy.data.materials.new(parts["bonds"]["material"])
        material.diffuse_color = colour("#9a9a9a")
        mesh.materials.append(material)
        obj = bpy.data.objects.new("bonds", mesh)
        bpy.context.scene.collection.objects.link(obj)


def export_parts(bpy: Any, parts: list[str], path: Path) -> list[str]:
    """Keep only the declared part meshes, applied, unparented, and export them."""
    dropped = []
    for obj in list(bpy.data.objects):
        if obj.type != "MESH" or obj.name not in parts:
            dropped.append(obj.name)
    bpy.ops.object.select_all(action="DESELECT")
    kept = [bpy.data.objects[name] for name in parts if name in bpy.data.objects]
    kept = [obj for obj in kept if obj.type == "MESH"]
    if not kept:
        raise ValueError("The builder created none of the declared parts")
    for obj in kept:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = kept[0]
    bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_animations=False,
        export_cameras=False,
        export_lights=False,
        export_extras=False,
    )
    return dropped[:20]


def world_bounds(objects: list[Any]) -> tuple[list[float], list[float]]:
    from mathutils import Vector

    corners = [obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    low = [min(c[i] for c in corners) for i in range(3)]
    high = [max(c[i] for c in corners) for i in range(3)]
    return low, high


def ray_tree(bpy: Any, obj: Any) -> Any:
    from mathutils.bvhtree import BVHTree  # type: ignore[import-not-found]

    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    vertices = [obj.matrix_world @ v.co for v in mesh.vertices]
    polygons = [tuple(p.vertices) for p in mesh.polygons]
    tree = BVHTree.FromPolygons(vertices, polygons)
    evaluated.to_mesh_clear()
    return tree


def perpendicular(axis: int) -> list[Any]:
    from mathutils import Vector

    others = [i for i in range(3) if i != axis]
    directions = []
    for index in others:
        for sign in (1, -1):
            value = [0.0, 0.0, 0.0]
            value[index] = float(sign)
            directions.append(Vector(value))
    return directions


def inner_radius(tree: Any, centre: Any, axis: int, outer: float) -> float | None:
    """Distance from the axis to an inward-facing wall, averaged over four directions.
    A hit whose normal faces the ray origin is the inside of a hollow wall; hitting an
    outward face first means the centre lies inside solid material."""
    radii = []
    for direction in perpendicular(axis):
        hit, normal, _, distance = tree.ray_cast(centre, direction, outer * 4 + 1)
        if hit is None:
            return None
        if normal.dot(direction) >= 0 or distance >= outer / 2 * 0.98:
            return None
        radii.append(float(distance))
    return sum(radii) / len(radii)


def measure(bpy: Any, build: dict[str, Any], glb: Path) -> dict[str, Any]:
    from mathutils import Vector

    spec = build["asset"]
    reset(bpy)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = {obj.name: obj for obj in bpy.data.objects if obj.type == "MESH"}
    bpy.context.view_layer.update()
    low, high = world_bounds(list(meshes.values()))
    triangles = 0
    for obj in meshes.values():
        obj.data.calc_loop_triangles()
        triangles += len(obj.data.loop_triangles)
    materials = {
        name: obj.material_slots[0].material.name
        for name, obj in meshes.items()
        if obj.material_slots and obj.material_slots[0].material is not None
    }
    results = []
    for requirement in spec["requirements"]:
        obj = meshes.get(requirement["part"])
        entry: dict[str, Any] = {"requirement_id": requirement["id"]}
        if obj is None:
            results.append({**entry, "status": "fail", "note": "Declared part is absent"})
            continue
        kind = requirement["kind"]
        if kind == "part_present":
            results.append({**entry, "status": "pass"})
            continue
        if kind == "material":
            observed = materials.get(obj.name, "")
            results.append(
                {
                    **entry,
                    "status": "pass" if observed == requirement["material"] else "fail",
                    "note": f"Material is {observed or 'unassigned'}"[:400],
                }
            )
            continue
        axis = AXES[requirement["axis"]]
        part_low, part_high = world_bounds([obj])
        extent = [part_high[i] - part_low[i] for i in range(3)]
        centre = Vector([(part_low[i] + part_high[i]) / 2 for i in range(3)])
        across = [extent[i] for i in range(3) if i != axis]
        outer = sum(across) / 2
        tree = ray_tree(bpy, obj)
        if kind == "opening":
            start = centre.copy()
            start[axis] = part_low[axis] - max(extent) - 1
            direction = Vector([1.0 if i == axis else 0.0 for i in range(3)])
            hit, _, _, _ = tree.ray_cast(start, direction, extent[axis] + 2 * max(extent) + 2)
            results.append(
                {
                    **entry,
                    "status": "pass" if hit is None else "fail",
                    "note": "Clear bore along the axis" if hit is None else "Axis is blocked",
                }
            )
            continue
        measure_name = requirement["measure"]
        measured: float
        if measure_name == "length":
            measured = extent[axis]
        elif measure_name == "outer_diameter":
            measured = outer
        else:
            radius = inner_radius(tree, centre, axis, outer)
            if radius is None:
                results.append(
                    {
                        **entry,
                        "status": "insufficient_evidence",
                        "expected": requirement["value"],
                        "note": "No inner wall found from the axis; the part may be solid",
                    }
                )
                continue
            measured = 2 * radius if measure_name == "inner_diameter" else outer / 2 - radius
        expected = requirement["value"]
        ok = abs(measured - expected) <= requirement["tolerance"] * expected + 1e-9
        results.append(
            {
                **entry,
                "status": "pass" if ok else "fail",
                "observed": round(measured, 6),
                "expected": expected,
            }
        )
    statuses = [r["status"] for r in results]
    return {
        "asset_sha256": "sha256:" + hashlib.sha256(glb.read_bytes()).hexdigest(),
        "unit": spec["unit"],
        "parts": sorted(meshes)[:64],
        "size": [round(high[i] - low[i], 6) for i in range(3)],
        "triangles": triangles,
        "part_materials": materials,
        "measurements": results,
        "complete": "insufficient_evidence" not in statuses,
        "passed": all(status == "pass" for status in statuses),
    }


def views(bpy: Any, output: Path, axis: int) -> None:
    """Four camera-only views of the imported artifact: overall, side, along the main
    axis (shows openings) and a close-up of one end. Nothing in the asset is moved."""
    from mathutils import Vector

    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    low, high = world_bounds(meshes)
    centre = Vector([(low[i] + high[i]) / 2 for i in range(3)])
    radius = max(1e-6, max(high[i] - low[i] for i in range(3)) / 2)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_cavity = True
    scene.render.resolution_x, scene.render.resolution_y = VIEW_SIZE
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    if scene.world is None:
        scene.world = bpy.data.worlds.new("Inspection")
    scene.world.color = (0.93, 0.94, 0.95)
    data = bpy.data.cameras.new("inspection")
    data.clip_start = radius * 0.01
    data.clip_end = radius * 200
    camera = bpy.data.objects.new("inspection", data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    along = Vector([1.0 if i == axis else 0.0 for i in range(3)])
    side = Vector([0.0, 0.0, 0.0])
    side[(axis + 1) % 3] = 1.0
    up = Vector([0.0, 0.0, 0.0])
    up[(axis + 2) % 3] = 1.0
    end = centre + along * (high[axis] - centre[axis])
    # Fit the bounding sphere inside the narrower (vertical) field of view.
    data.sensor_fit = "HORIZONTAL"
    vertical = 2 * math.atan(math.tan(data.angle / 2) * VIEW_SIZE[1] / VIEW_SIZE[0])
    distance = radius * 1.15 / math.sin(vertical / 2)
    half = high[axis] - centre[axis]
    across = max(1e-6, max(high[i] - low[i] for i in range(3) if i != axis) / 2)
    poses = [
        (centre, (side + up * 0.6 + along * 0.5).normalized() * distance),
        (centre, side * distance),
        # Along the axis, fit the cross-section so openings fill the frame.
        (centre, along * (across * 1.3 / math.sin(vertical / 2) + half) + up * across * 0.02),
        (end, (side + up * 0.4 + along * 0.4).normalized() * distance * 0.4),
    ]
    for index, (target, offset) in enumerate(poses):
        camera.location = target + offset
        camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = str(output / f"view-{index}.png")
        bpy.ops.render.render(write_still=True)


def main() -> None:
    import bpy  # type: ignore[import-not-found]

    request_path, output_path, source_path = sys.argv[sys.argv.index("--") + 1 :]
    request = json.loads(Path(request_path).read_text())
    spec, output = request["spec"], Path(output_path)
    build = spec["params"]
    parts = [part["name"] for part in build["asset"]["parts"]]
    reset(bpy)
    if build.get("code") is not None:
        run_builder(bpy, Path(source_path).read_text(), spec["seed"])
    else:
        convert_atoms(bpy, build)
    glb = output / "asset.glb"
    dropped = export_parts(bpy, parts, glb)
    report = measure(bpy, build, glb)
    axes = [r.get("axis", "z") for r in build["asset"]["requirements"] if r["kind"] != "material"]
    views(bpy, output, AXES[axes[0] if axes else "z"])
    (output / "report.json").write_text(json.dumps(report, sort_keys=True))
    (output / "blender.json").write_text(
        json.dumps(
            {
                "blender": bpy.app.version_string,
                "python": platform.python_version(),
                "dropped_objects": dropped,
            }
        )
    )


if __name__ == "__main__":
    main()
