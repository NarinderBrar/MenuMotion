"""Opt-in gVisor check for the fixed-source generated Blender route."""

import io
import os
import subprocess
import threading
from pathlib import Path
from typing import Literal

import pytest
from menumotion_agent.adapters.blender_code import BlenderCodeAdapter
from menumotion_agent.adapters.code_policy import code_hash
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.manim_adapter import png_matches
from menumotion_agent.ingest_runner import run_ingest
from PIL import Image, ImageStat

from menumotion_specs.models import CodeFallback, CodeScene, RenderSpec, StyleGuide, Timing


def image_available() -> bool:
    if os.environ.get("MENUMOTION_INTEGRATION") != "1":
        return False
    try:
        return (
            subprocess.run(
                ["docker", "image", "inspect", "menumotion-blender:local"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            ).returncode
            == 0
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


pytestmark = pytest.mark.skipif(
    not image_available(),
    reason="Requires MENUMOTION_INTEGRATION=1 and menumotion-blender:local",
)

CODE = """palette_colour = "#38bdf8"
def build_scene(bpy, scene):
    material = bpy.data.materials.new("Fixture material")
    material.diffuse_color = (0.22, 0.74, 0.86, 1.0)
    mesh = bpy.data.meshes.new("Fixture mesh")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    mesh.update()
    obj = bpy.data.objects.new("Fixture triangle", mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(material)
    accent = bpy.data.materials.new("Fixture accent")
    accent.use_nodes = True
    accent.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = colour(
        "#f97316"
    )
    bpy.ops.mesh.primitive_cube_add(size=0.5, location=(0, -0.8, 0))
    cross = bpy.context.object
    cross.data.materials.append(accent)
    cross.location.x += random.uniform(-0.05, 0.05)
    cross.location.y += random.random() * 0.05
    curves = bpy.data.curves
    path = curves.new("Fixture path", type="CURVE")
    path.dimensions = "3D"
    path.bevel_depth = 0.02
    spline = path.splines.new(type="POLY")
    spline.points.add(1)
    spline.points[0].co = (-0.7, 0.8, 0, 1)
    spline.points[1].co = (0.7, 0.8, 0, 1)
    dot = bpy.data.objects.new("Fixture path", path)
    scene.collection.objects.link(dot)
    dot.data.materials.append(accent)
    for text, parent in [("Fixture", obj)]:
        label = curves.new("Fixture label", type="FONT")
        label.body = text
        label.size = 0.12
        text_object = bpy.data.objects.new("Fixture label", label)
        text_object.parent = parent
        scene.collection.objects.link(text_object)
    obj.location = (-0.6, 0, 0)
    obj.keyframe_insert(data_path="location", frame=1)
    obj.location = (0.6, 0, 0)
    obj.keyframe_insert(data_path="location", frame=61)
    light_data = bpy.data.lights.new("Fixture light", type="AREA")
    light_data.energy = 500
    light = bpy.data.objects.new("Fixture light", light_data)
    scene.collection.objects.link(light)
    light.location = (0, 0, 4)
    camera_data = bpy.data.cameras.new("Fixture camera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = 3.0
    camera = bpy.data.objects.new("Fixture camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0.5, 0.5, 5)
    scene.camera = camera
"""


@pytest.mark.parametrize("quality", ["still", "preview", "final"])
@pytest.mark.parametrize("render_style", ["shaded", "realistic"])
def test_generated_blender_canned_source_in_offline_sandbox(
    tmp_path: Path,
    quality: Literal["still", "preview", "final"],
    render_style: Literal["shaded", "realistic"],
) -> None:
    payload = CodeScene(
        adapter="blender_code",
        code=CODE,
        code_hash=code_hash(CODE),
        facts=["Fixture"],
        duration_s=2,
        style=StyleGuide(
            background="#101827",
            foreground="#ffffff",
            palette=["#38bdf8", "#f97316"],
            font="DejaVu Sans",
            direction="Synthetic fixture",
        ),
        fallback=CodeFallback(
            adapter="manim",
            template="title_card@1",
            params={"title": "Fixture"},
        ),
        attempts=1,
        render_style=render_style,
    )
    adapter = BlenderCodeAdapter()
    frames = 1 if quality == "still" else 4
    tier = tier_settings(quality)
    spec = RenderSpec(
        adapter="blender_code",
        adapter_version=adapter.version,
        template="generated_blender@1",
        params=payload.model_dump(mode="json"),
        inputs=[],
        timing=Timing(fps=tier.fps, frames=frames),
        quality=quality,
        resolution=list(tier.resolution),
        alpha=False,
        seed=42,
    )
    assert adapter.validate(spec) == []
    produced = 0
    hashes: set[str] = set()
    for index, chunk in enumerate(adapter.plan(spec)):
        inputs, output = tmp_path / f"input-{index}", tmp_path / f"output-{index}"
        inputs.mkdir()
        output.mkdir()
        (inputs / "request.json").write_text(chunk.model_dump_json())
        manifest = run_ingest(
            inputs,
            output,
            lambda: None,
            threading.Event(),
            image="menumotion-blender:local",
            memory="3g",
            timeout_seconds=180,
            output_size="16m",
        )
        assert manifest["status"] == "accepted", manifest
        files = [item for item in manifest["files"] if item["path"].endswith(".png")]
        assert len(files) == chunk.end_frame - chunk.start_frame
        for entry in files:
            content = (output / "files" / entry["sha256"][7:]).read_bytes()
            assert png_matches(content, spec)
            with Image.open(io.BytesIO(content)) as image:
                assert max(ImageStat.Stat(image.convert("RGB")).stddev) > 2, "Blank fixture frame"
            hashes.add(entry["sha256"])
        produced += len(files)
    assert produced == frames
    if frames > 1:
        assert len(hashes) > 1, "Animation frames must advance along the fixed timeline"
