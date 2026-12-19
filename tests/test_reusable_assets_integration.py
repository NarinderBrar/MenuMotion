"""Opt-in gVisor checks for reusable assets (plan Phase 7) with synthetic fixtures only.

A: a hollow tube built once, measured on its exported GLB, then reused by two scenes
with different cameras. D: a solid tube fails its bore check, and a tampered asset file
is refused. C: a small molecule converted from PDB coordinates and CONECT bonds.
"""

import hashlib
import io
import threading
from pathlib import Path
from typing import Any

from menumotion_agent.adapters.blender_asset import TEMPLATE, VIEW_RESOLUTION, BlenderAssetAdapter
from menumotion_agent.adapters.blender_code import BlenderCodeAdapter
from menumotion_agent.adapters.code_policy import code_hash
from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.ingest_runner import run_ingest
from menumotion_api.planner.assets import ASSET_EXAMPLE
from menumotion_api.planner.structures import coordinate_build
from PIL import Image, ImageStat
from test_generated_blender_integration import pytestmark  # noqa: F401  (same opt-in)

from menumotion_specs.models import (
    ArtifactRef,
    AssetBuildSpec,
    AssetInstance,
    AssetSpec,
    CodeFallback,
    CodeScene,
    GeometryReport,
    RenderSpec,
    StyleGuide,
    Timing,
)

TUBE = AssetSpec.model_validate(
    {
        "id": "microbot_tube",
        "subject": "Rolled-up tubular microbot",
        "kind": "mechanical",
        "status": "illustrative",
        "unit": "um",
        "parts": [{"name": "shell", "role": "Rolled tube wall", "material": "platinum"}],
        "requirements": [
            {"id": "shell_present", "kind": "part_present", "part": "shell"},
            {"id": "bore", "kind": "opening", "part": "shell", "axis": "z"},
            {
                "id": "length",
                "kind": "dimension",
                "part": "shell",
                "measure": "length",
                "value": 50,
            },
            {
                "id": "outer",
                "kind": "dimension",
                "part": "shell",
                "measure": "outer_diameter",
                "value": 10,
            },
            {
                "id": "inner",
                "kind": "dimension",
                "part": "shell",
                "measure": "inner_diameter",
                "value": 8.4,
            },
            {
                "id": "wall",
                "kind": "dimension",
                "part": "shell",
                "measure": "wall_thickness",
                "value": 0.8,
            },
            {"id": "metal", "kind": "material", "part": "shell", "material": "platinum"},
        ],
    }
)
SOLID = """def build_asset(bpy):
    bpy.ops.mesh.primitive_cylinder_add(radius=5.0, depth=50.0, vertices=48)
    obj = bpy.context.object
    obj.name = "shell"
    mat = bpy.data.materials.new("platinum")
    mat.diffuse_color = colour("#b8bcc4")
    obj.data.materials.append(mat)
"""
SCENE = """def build_scene(bpy, scene):
    first = asset("microbot_tube")
    first.scale = (0.04, 0.04, 0.04)
    first.location = (-1.0, 0, 0)
    first.keyframe_insert(data_path="location", frame=1)
    first.location = (1.0, 0, 0)
    first.keyframe_insert(data_path="location", frame=60)
    second = asset("microbot_tube")
    second.scale = (0.03, 0.03, 0.03)
    second.location = (0, 1.2, 0)
    second.rotation_euler = (math.radians(90), 0, 0)
    light = bpy.data.objects.new("Key", bpy.data.lights.new("Key", type="AREA"))
    scene.collection.objects.link(light)
    light.location = (2, -2, 4)
    cam_data = bpy.data.cameras.new("Camera")
    cam = bpy.data.objects.new("Camera", cam_data)
    scene.collection.objects.link(cam)
    cam.location = CAMERA
    cam.rotation_euler = ROTATION
    scene.camera = cam
"""
WATER = """HETATM    1  O   HOH A   1       0.000   0.000   0.000  1.00  0.00           O
HETATM    2  H1  HOH A   1       0.957   0.000   0.000  1.00  0.00           H
HETATM    3  H2  HOH A   1      -0.240   0.927   0.000  1.00  0.00           H
CONECT    1    2    3
END
"""


def sandbox(tmp_path: Path, name: str, spec: RenderSpec, files: dict[str, bytes]) -> Any:
    from menumotion_agent.adapters.sdk import Chunk

    inputs, output = tmp_path / f"{name}-in", tmp_path / f"{name}-out"
    inputs.mkdir()
    output.mkdir()
    for file_name, raw in files.items():
        (inputs / file_name).write_bytes(raw)
    end = spec.timing.frames if spec.adapter == "blender_code" else 1
    (inputs / "request.json").write_text(
        Chunk(spec=spec, start_frame=0, end_frame=end).model_dump_json()
    )
    manifest = run_ingest(
        inputs,
        output,
        lambda: None,
        threading.Event(),
        image="menumotion-blender:local",
        memory="3g",
        timeout_seconds=200,
        output_size="60m",
    )
    files_out = {
        entry["path"]: (output / "files" / entry["sha256"][7:]).read_bytes()
        for entry in manifest.get("files", [])
    }
    return manifest, files_out


def build(tmp_path: Path, name: str, request: AssetBuildSpec) -> tuple[Any, dict[str, bytes]]:
    adapter = BlenderAssetAdapter()
    spec = RenderSpec(
        adapter="blender_asset",
        adapter_version=adapter.version,
        template=TEMPLATE,
        params=request.model_dump(mode="json", exclude_none=True),
        inputs=[],
        quality="still",
        resolution=list(VIEW_RESOLUTION),
        timing=Timing(fps=30, frames=1),
        alpha=False,
        seed=42,
    )
    assert adapter.validate(spec) == []
    manifest, files = sandbox(tmp_path, name, spec, {})
    return manifest, files


def visible(raw: bytes) -> bool:
    with Image.open(io.BytesIO(raw)) as image:
        return max(ImageStat.Stat(image.convert("RGB")).stddev) > 2


def scene_spec(glb: ArtifactRef, camera: str, rotation: str) -> RenderSpec:
    code = SCENE.replace("CAMERA", camera).replace("ROTATION", rotation)
    payload = CodeScene(
        adapter="blender_code",
        code=code,
        code_hash=code_hash(code),
        facts=["Synthetic tube"],
        duration_s=2,
        style=StyleGuide(
            background="#101827",
            foreground="#ffffff",
            palette=["#38bdf8", "#f97316"],
            font="DejaVu Sans",
            direction="Synthetic fixture",
        ),
        fallback=CodeFallback(adapter="manim", template="title_card@1", params={"title": "T"}),
        attempts=1,
        assets=[
            AssetInstance(
                asset_id="microbot_tube", identity="sha256:" + "0" * 64, glb=glb, parts=["shell"]
            )
        ],
    )
    adapter = BlenderCodeAdapter()
    tier = tier_settings("preview")
    spec = RenderSpec(
        adapter="blender_code",
        adapter_version=adapter.version,
        template="generated_blender@1",
        params=payload.model_dump(mode="json"),
        inputs=[glb],
        timing=Timing(fps=tier.fps, frames=2),
        quality="preview",
        resolution=list(tier.resolution),
        alpha=False,
        seed=42,
    )
    assert adapter.validate(spec) == []
    return spec


def test_hollow_tube_is_built_measured_and_reused_by_two_shots(tmp_path: Path) -> None:
    request = AssetBuildSpec(asset=TUBE, code=ASSET_EXAMPLE, code_hash=code_hash(ASSET_EXAMPLE))
    manifest, files = build(tmp_path, "tube", request)
    assert manifest["status"] == "accepted", manifest
    glb = files["asset.glb"]
    report = GeometryReport.model_validate_json(files["report.json"])
    assert report.asset_sha256 == "sha256:" + hashlib.sha256(glb).hexdigest()
    statuses = {m.requirement_id: m.status for m in report.measurements}
    assert statuses == {k: "pass" for k in statuses}, report.measurements
    assert report.passed and report.complete and report.parts == ["shell"]
    assert report.part_materials == {"shell": "platinum"}
    views = [files[f"view-{i}.png"] for i in range(4)]
    assert all(visible(v) for v in views) and len(set(views)) == 4

    ref = ArtifactRef(name="asset_microbot_tube", sha256=report.asset_sha256)
    shots = []
    for name, camera, rotation in (
        ("wide", "(0, -6, 3)", "(math.radians(63), 0, 0)"),
        ("close", "(2.5, -2.5, 1.2)", "(math.radians(75), 0, math.radians(45))"),
    ):
        manifest, frames = sandbox(
            tmp_path, name, scene_spec(ref, camera, rotation), {ref.name: glb}
        )
        assert manifest["status"] == "accepted", manifest
        pngs = [raw for path, raw in sorted(frames.items()) if path.endswith(".png")]
        assert len(pngs) == 2 and all(visible(p) for p in pngs)
        assert pngs[0] != pngs[1], "Instance motion must advance between frames"
        shots.append(pngs[0])
        staged = (tmp_path / f"{name}-in" / ref.name).read_bytes()
        assert hashlib.sha256(staged).hexdigest() == report.asset_sha256[7:]
    assert shots[0] != shots[1], "Each shot supplies its own camera"


def test_solid_tube_fails_its_bore_check(tmp_path: Path) -> None:
    manifest, files = build(
        tmp_path, "solid", AssetBuildSpec(asset=TUBE, code=SOLID, code_hash=code_hash(SOLID))
    )
    assert manifest["status"] == "accepted", manifest
    report = GeometryReport.model_validate_json(files["report.json"])
    statuses = {m.requirement_id: m.status for m in report.measurements}
    assert statuses["bore"] == "fail"
    assert statuses["inner"] == statuses["wall"] == "insufficient_evidence"
    assert statuses["outer"] == statuses["length"] == "pass"
    assert not report.passed and not report.complete


def test_tampered_asset_file_is_refused(tmp_path: Path) -> None:
    request = AssetBuildSpec(asset=TUBE, code=ASSET_EXAMPLE, code_hash=code_hash(ASSET_EXAMPLE))
    _, files = build(tmp_path, "source", request)
    report = GeometryReport.model_validate_json(files["report.json"])
    ref = ArtifactRef(name="asset_microbot_tube", sha256=report.asset_sha256)
    spec = scene_spec(ref, "(0, -6, 3)", "(math.radians(63), 0, 0)")
    manifest, _ = sandbox(tmp_path, "tampered", spec, {ref.name: files["asset.glb"] + b"\0"})
    assert manifest["status"] == "rejected"


def test_molecule_converts_from_stated_coordinates_and_bonds(tmp_path: Path) -> None:
    request = coordinate_build(
        WATER, "pdb", asset_id="water", subject="Water molecule", evidence_id="structure-1"
    )
    assert [p.name for p in request.asset.parts] == ["h", "o", "bonds"]
    assert request.bonds == [[0, 1], [0, 2]]
    manifest, files = build(tmp_path, "water", request)
    assert manifest["status"] == "accepted", manifest
    report = GeometryReport.model_validate_json(files["report.json"])
    assert report.passed and sorted(report.parts) == ["bonds", "h", "o"]
    assert max(report.size) < 0.3  # About 0.15 nm across: coordinates were not rescaled.
