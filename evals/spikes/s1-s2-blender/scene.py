"""Trusted synthetic tube/bubbles illustration, with absolute-time bubble motion."""

import math
import random

import bpy
from mathutils import Vector


def material(name, color, metallic=0, transmission=0, roughness=0.25, ior=1.45):
    result = bpy.data.materials.new(name)
    result.use_nodes = True
    shader = result.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Transmission Weight"].default_value = transmission
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["IOR"].default_value = ior
    return result


def assign(obj, name, mat):
    obj.name = name
    obj.data.materials.append(mat)
    for face in obj.data.polygons:
        face.use_smooth = True


def place_bubbles(seconds):
    for obj in bpy.data.objects:
        if "bubble_phase" not in obj:
            continue
        age = (obj["bubble_phase"] + seconds * obj["bubble_speed"]) % 1
        obj.location = (
            1.55 + age * 0.8,
            math.sin(obj["bubble_phase"] * math.tau) * 0.25,
            0.65 + age * 2.3,
        )


def build_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene["template"] = "synthetic-tube-and-bubbles@1"
    scene["seed"] = 42
    scene.render.engine = "CYCLES"
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "AgX"
    scene.render.fps = 30
    glass = material("glass", (0.85, 0.95, 1), transmission=1, roughness=0.03)
    brass = material("brass", (0.64, 0.36, 0.09), metallic=0.95)
    steel = material("steel", (0.17, 0.24, 0.3), metallic=0.9)
    fluid = material("fluid", (0.04, 0.34, 0.45), transmission=0.7, roughness=0.08)
    bubble = material("bubble", (0.9, 0.97, 1), transmission=1, roughness=0.015, ior=1.1)
    ground = material("ground", (0.13, 0.17, 0.23), roughness=0.4)
    accent = material("target-ring", (0.05, 0.42, 0.63), metallic=0.5)

    # Four rings form closed outer/inner walls and two annular ends.
    count = 64
    vertices = []
    for x, radius in [(-1.4, 0.38), (1.4, 0.38), (-1.4, 0.31), (1.4, 0.31)]:
        for index in range(count):
            angle = math.tau * index / count
            vertices.append((x, radius * math.cos(angle), 0.65 + radius * math.sin(angle)))
    faces = []
    for i in range(count):
        j = (i + 1) % count
        faces.extend(
            [
                (i, j, count + j, count + i),
                (2 * count + i, 3 * count + i, 3 * count + j, 2 * count + j),
                (i, 2 * count + i, 2 * count + j, j),
                (count + i, count + j, 3 * count + j, 3 * count + i),
            ]
        )
    mesh = bpy.data.meshes.new("hollow-tube")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    tube = bpy.data.objects.new("tube", mesh)
    scene.collection.objects.link(tube)
    assign(tube, "tube", glass)

    for x in (-1.4, 1.4):
        bpy.ops.mesh.primitive_torus_add(
            major_segments=64,
            minor_segments=12,
            location=(x, 0, 0.65),
            rotation=(0, math.pi / 2, 0),
            major_radius=0.345,
            minor_radius=0.045,
        )
        assign(bpy.context.object, f"brass-rim-{x}", brass)
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=64, radius=0.27, depth=2.6, location=(0, 0, 0.65), rotation=(0, math.pi / 2, 0)
    )
    assign(bpy.context.object, "fluid", fluid)

    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=48, ring_count=24, radius=0.3, location=(-1, -1.2, 0.31)
    )
    janus = bpy.context.object
    assign(janus, "janus-sphere", brass)
    janus.data.materials.append(steel)
    for face in janus.data.polygons:
        face.material_index = int(face.center.x < 0)
    rng = random.Random(42)
    for index in range(16):
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=24, ring_count=12, radius=rng.uniform(0.06, 0.14)
        )
        obj = bpy.context.object
        assign(obj, f"bubble-{index:02}", bubble)
        obj["bubble_phase"] = rng.random()
        obj["bubble_speed"] = rng.uniform(0.15, 0.3)
    place_bubbles(0)
    bpy.ops.mesh.primitive_plane_add(size=200)
    assign(bpy.context.object, "ground", ground)
    bpy.ops.mesh.primitive_torus_add(
        major_segments=96,
        minor_segments=12,
        major_radius=1.8,
        minor_radius=0.015,
        location=(0, 0, 0.025),
    )
    assign(bpy.context.object, "target-ring", accent)

    world = bpy.data.worlds.new("studio-world")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.15, 0.19, 0.25, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.3
    scene.world = world
    for name, location, energy, size in [
        ("key", (1, -4, 6), 1000, 5),
        ("fill", (-4, -1, 3), 500, 4),
        ("rim", (2, 4, 5), 1200, 3),
    ]:
        light = bpy.data.lights.new(name, "AREA")
        light.energy = energy
        light.shape = "DISK"
        light.size = size
        obj = bpy.data.objects.new(name, light)
        scene.collection.objects.link(obj)
        obj.location = location
        obj.rotation_euler = (
            (Vector((0, 0, 0.8)) - obj.location).to_track_quat("-Z", "Y").to_euler()
        )
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    scene.collection.objects.link(camera)
    camera.location = (5, -8, 4.5)
    camera.rotation_euler = (
        (Vector((0.3, 0, 1)) - camera.location).to_track_quat("-Z", "Y").to_euler()
    )
    camera.data.lens = 48
    scene.camera = camera
    return scene
