"""Reusable assets (plan Phase 7) with fake providers and a fake sandbox build."""

import hashlib
from copy import deepcopy
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from menumotion_agent.adapters.blender_code import BlenderCodeAdapter
from menumotion_agent.adapters.blender_code_policy import (
    asset_calls,
    check_asset_code,
    check_blender_code,
)
from menumotion_agent.adapters.code_policy import code_hash
from menumotion_api.llm.attribution import attribute
from menumotion_api.planner.assets import (
    ASSET_EXAMPLE,
    AssetCode,
    BuildResult,
    Subject,
    ground,
    identity,
    subjects,
)
from menumotion_api.planner.generated_video import CodeOutput
from menumotion_api.planner.structures import coordinate_build, parse_xyz
from test_generated_video import (
    BLENDER_CODE,
    FakeGateway,
    blender_document,
    blender_payload,
    frames,
    run,
)

from menumotion_specs.models import (
    ArtifactRef,
    AssetInstance,
    AssetSpec,
    CodeScene,
    GeometryMeasurement,
    GeometryReport,
    RenderSpec,
    Timing,
)

DIRECTION = {
    "renderer": "blender_workbench",
    "renderer_reason": "Spatial tube geometry.",
    "three_d_fit": 3,
    "visual_intent": "A tubular microbot moves through fluid.",
    "objects": ["Tubular microbot", "fuel"],
    "motion": "The microbot advances.",
    "camera": "Slow orbit.",
}


def spec(**changes: Any) -> AssetSpec:
    value: dict[str, Any] = {
        "id": "draft",
        "subject": "Tubular microbot",
        "kind": "mechanical",
        "status": "source_derived",
        "unit": "um",
        "parts": [{"name": "shell", "role": "Tube wall", "material": "platinum"}],
        "requirements": [
            {"id": "bore", "kind": "opening", "part": "shell"},
            {
                "id": "length",
                "kind": "dimension",
                "part": "shell",
                "measure": "length",
                "value": 50,
                "evidence_ids": ["ev-1"],
            },
        ],
    }
    value.update(changes)
    return AssetSpec.model_validate(value)


def report(sha: str, passed: bool = True) -> GeometryReport:
    return GeometryReport(
        asset_sha256=sha,
        unit="um",
        parts=["shell"],
        size=[10.0, 10.0, 50.0],
        triangles=384,
        part_materials={"shell": "platinum"},
        measurements=[
            GeometryMeasurement(requirement_id="bore", status="pass" if passed else "fail"),
        ],
        complete=True,
        passed=passed,
    )


GLB = b"glTF" + b"\0" * 64
SCENE_WITH_ASSET = BLENDER_CODE.replace(
    "    scene.camera = camera\n",
    '    tube = asset("microbot")\n    tube.location = (0, 0, 0)\n    scene.camera = camera\n',
)


class AssetGateway(FakeGateway):
    config = SimpleNamespace(reusable_assets=True)

    def __init__(self, codes: list[str], asset_code: str = ASSET_EXAMPLE, **kwargs: Any):
        super().__init__(codes, **kwargs)
        self.asset_code = asset_code
        self.asset_calls: list[str] = []

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        output = args[6]
        if output is AssetSpec:
            self.calls.append({"prompt": args[4], "context": deepcopy(args[5]), "output": output})
            self.asset_calls.append("spec")
            statement = args[5]["cited_evidence"][0]
            value = spec(
                requirements=[
                    {"id": "bore", "kind": "opening", "part": "shell"},
                    {
                        "id": "length",
                        "kind": "dimension",
                        "part": "shell",
                        "measure": "length",
                        "value": 50,
                        "evidence_ids": [statement["id"]],
                    },
                ]
            )
            return {"id": str(uuid4()), "status": "succeeded", "result": value.model_dump()}
        if output is AssetCode:
            self.calls.append({"prompt": args[4], "context": deepcopy(args[5]), "output": output})
            self.asset_calls.append("code")
            return {"id": str(uuid4()), "status": "succeeded", "result": {"code": self.asset_code}}
        return super().run(*args, **kwargs)


def two_scene_document(statement: str = "The tube is 50 um long.") -> dict[str, Any]:
    doc = blender_document()
    first = doc["storyboard"]["scenes"][0]
    first["direction"] = deepcopy(DIRECTION)
    cited = {ref["evidence_id"] for ref in first["sources"]}
    item = next(i for i in doc["evidence"]["items"] if i["id"] in cited)
    key = next(k for k in ("statement", "caption", "expression") if item.get(k))
    item[key] = statement
    second = deepcopy(first)
    second.update(id="s-two", title="Second")
    second["narration"] = {**first["narration"], "start": 4, "end": 8}
    second["direction"]["objects"] = ["tubular  microbot!"]
    doc["storyboard"]["scenes"].append(second)
    return doc


def fake_build(passed: bool = True) -> Any:
    calls: list[Any] = []

    def build(request: Any, heartbeat: Any) -> BuildResult:
        calls.append(request)
        sha = "sha256:" + hashlib.sha256(GLB).hexdigest()
        return BuildResult(
            glb=GLB, report=report(sha, passed), views=tuple(b"png" for _ in range(4))
        )

    build.calls = calls  # type: ignore[attr-defined]
    return build


def test_subjects_need_two_blender_scenes_and_normalise_names() -> None:
    scenes = [
        {"id": "a", "direction": {**DIRECTION, "objects": ["Tubular microbot", "fuel"]}},
        {"id": "b", "direction": {**DIRECTION, "objects": ["tubular-microbot"]}},
        {"id": "c", "direction": {**DIRECTION, "renderer": "manim", "objects": ["fuel"]}},
        {"id": "d", "direction": {**DIRECTION, "objects": ["Platinum layer"]}},
    ]
    assert subjects(scenes) == [Subject("microbot", "microbot", ("a", "b"))]
    assert subjects(scenes[2:]) == []


def test_grounding_keeps_only_values_stated_in_cited_evidence() -> None:
    subject = Subject("tube", "Tube", ("a", "b"))
    grounded = ground(spec(), subject, {"ev-1": "The tube is 50 um long."})
    assert grounded.id == "tube" and grounded.status == "source_derived"
    assert grounded.sources == ["ev-1"]
    assert any(r.kind == "part_present" for r in grounded.requirements)
    invented = ground(spec(), subject, {"ev-1": "The tube is 5 um wide."})
    assert invented.status == "illustrative" and invented.sources == []
    assert "not stated in the cited evidence" in invented.missing[0]
    foreign = ground(spec(), subject, {"other": "50 um"})
    assert foreign.status == "illustrative"


def test_identity_tracks_geometry_not_shots() -> None:
    base = spec()
    assert identity(base) == identity(spec())
    assert identity(base) != identity(spec(unit="nm"))


def test_scene_checker_allows_only_attached_literal_assets() -> None:
    def payload(code: str, assets: list[str]) -> CodeScene:
        return blender_payload(code).model_copy(
            update={
                "assets": [
                    AssetInstance(
                        asset_id=a,
                        identity="sha256:" + "1" * 64,
                        glb=ArtifactRef(name=f"asset_{a}", sha256="sha256:" + "2" * 64),
                        parts=["shell"],
                    )
                    for a in assets
                ]
            }
        )

    assert check_blender_code(payload(SCENE_WITH_ASSET, ["microbot"])) == []
    assert asset_calls(SCENE_WITH_ASSET) == {"microbot"}
    assert check_blender_code(payload(SCENE_WITH_ASSET, []))
    dynamic = SCENE_WITH_ASSET.replace('asset("microbot")', 'asset("tubular_" + "x")')
    assert check_blender_code(payload(dynamic, ["microbot"]))
    rebound = SCENE_WITH_ASSET.replace(
        "    scene.camera = camera\n", "    asset = 1\n    scene.camera = camera\n"
    )
    assert check_blender_code(payload(rebound, ["microbot"]))


def test_asset_builder_checks() -> None:
    assert check_asset_code(ASSET_EXAMPLE) == []
    labelled = ASSET_EXAMPLE + (
        '    label = bpy.data.curves.new("L", type="FONT")\n    label.body = "50 um"\n'
    )
    assert any("locked facts" in e for e in check_asset_code(labelled))
    assert check_asset_code(
        ASSET_EXAMPLE.replace("import", "").replace("def build_asset", "def other")
    )
    assert check_asset_code("import os\n" + ASSET_EXAMPLE)


def test_scene_payload_without_assets_keeps_its_historical_shape() -> None:
    assert "assets" not in blender_payload().model_dump(mode="json")


def test_blender_scene_inputs_must_be_exactly_its_assets() -> None:
    adapter = BlenderCodeAdapter()
    glb = ArtifactRef(name="asset_tube", sha256="sha256:" + "3" * 64)
    payload = blender_payload(SCENE_WITH_ASSET.replace("microbot", "tube")).model_copy(
        update={
            "assets": [
                AssetInstance(asset_id="tube", identity="sha256:" + "1" * 64, glb=glb, parts=["s"])
            ]
        }
    )

    def spec_with(inputs: list[ArtifactRef]) -> RenderSpec:
        return RenderSpec(
            adapter="blender_code",
            adapter_version=adapter.version,
            template="generated_blender@1",
            params=payload.model_dump(mode="json"),
            inputs=inputs,
            quality="storyboard",
            resolution=[640, 360],
            timing=Timing(fps=1, frames=1),
            alpha=False,
            seed=42,
        )

    message = "Generated Blender inputs must be exactly the declared assets"
    assert message not in [i.message for i in adapter.validate(spec_with([glb]))]
    assert message in [i.message for i in adapter.validate(spec_with([]))]
    other = ArtifactRef(name="asset_tube", sha256="sha256:" + "4" * 64)
    assert message in [i.message for i in adapter.validate(spec_with([other]))]


def test_shared_subject_is_built_once_and_reused_by_both_scenes() -> None:
    gateway = AssetGateway([SCENE_WITH_ASSET])
    build = fake_build()
    renders: list[Any] = []

    def render(payload: CodeScene, heartbeat: Any, files: dict[str, bytes] | None = None) -> Any:
        renders.append((payload, files))
        return frames()

    doc = two_scene_document()
    result = run(
        doc,
        gateway,
        render=render,
        build_asset=build,
        load_assets=lambda store, project, owner, instances: {i.glb.name: GLB for i in instances},
    )
    storyboard = result["storyboard"]
    (record,) = storyboard["assets"]
    assert record["status"] == "ready"
    assert sorted(record["scenes"]) == sorted(s["id"] for s in storyboard["scenes"])
    assert record["spec"]["status"] == "source_derived"
    assert len(build.calls) == 1 and gateway.asset_calls == ["spec", "code"]
    code_contexts = [c["context"] for c in gateway.calls if c["output"] is CodeOutput]
    assert len(code_contexts) == 2
    assert all(c["assets"][0]["id"] == "microbot" for c in code_contexts)
    assert all("asset" in c["allowed_calls"] for c in code_contexts)
    for scene in storyboard["scenes"]:
        assert scene["generation"]["route"] == "generated"
        (instance,) = scene["visual"]["params"]["assets"]
        assert instance["glb"]["sha256"] == record["glb"]["sha256"]
        # Asset calls are recorded on the asset, not on each scene.
        assert not set(record["request_ids"]) & set(scene["generation"]["request_ids"])
    assert all(files == {record["glb"]["name"]: GLB} for _, files in renders)

    # A scoped regeneration with an unchanged specification never rebuilds the mesh.
    rerun = deepcopy(result)
    target = next(s for s in rerun["storyboard"]["scenes"] if s["id"] == "s-two")
    target["visual"] = target["visual"]["params"]["fallback"]  # As regenerate_scene does.
    again = run(
        rerun,
        AssetGateway([SCENE_WITH_ASSET]),
        render=render,
        build_asset=build,
        load_assets=lambda *a: {record["glb"]["name"]: GLB},
        scene_ids={"s-two"},
    )
    assert len(build.calls) == 1
    assert again["storyboard"]["assets"][0]["identity"] == record["identity"]

    calls = [
        {
            "request_id": rid,
            "stage": "combined_plan",
            "prompt_version": "asset-spec-v1" if i == 0 else "asset-build-v1",
            "provider": "claude_code",
            "status": "succeeded",
            "is_simulated": False,
            "usage_confirmed": True,
            "tokens_in": 1000,
            "tokens_out": 100,
            "cache_read_input_tokens": 0,
            "created_at": i,
        }
        for i, rid in enumerate(record["request_ids"])
    ]
    usage = attribute(calls, storyboard["scenes"], {}, storyboard["assets"])
    (row,) = usage["assets"]
    assert row["tokens"] == 2200 and row["build_attempts"] == 1
    assert sorted(row["used_by"]) == sorted(s["id"] for s in storyboard["scenes"])
    assert usage["unlinked_tokens"] == 0  # Counted once on the asset, not per scene.


def test_scene_that_does_not_call_the_asset_carries_no_asset_input() -> None:
    gateway = AssetGateway([BLENDER_CODE])
    result = run(two_scene_document(), gateway, build_asset=fake_build(), load_assets=lambda *a: {})
    assert result["storyboard"]["assets"][0]["status"] == "ready"
    assert all("assets" not in s["visual"]["params"] for s in result["storyboard"]["scenes"])


@pytest.mark.parametrize(
    ("asset_code", "passed", "reason"),
    [
        (ASSET_EXAMPLE, False, "Geometry checks did not pass"),
        ("import os\n" + ASSET_EXAMPLE, True, "Builder code failed checks"),
    ],
)
def test_failed_assets_are_recorded_and_scenes_generate_without_them(
    asset_code: str, passed: bool, reason: str
) -> None:
    gateway = AssetGateway([BLENDER_CODE], asset_code=asset_code)
    build = fake_build(passed)
    result = run(two_scene_document(), gateway, build_asset=build, load_assets=lambda *a: {})
    (record,) = result["storyboard"]["assets"]
    assert record["status"] == "failed" and record["reason"].startswith(reason)
    assert record["source"]  # Rejected source is retained for diagnosis.
    for scene in result["storyboard"]["scenes"]:
        assert scene["generation"]["route"] == "generated"
    contexts = [c["context"] for c in gateway.calls if c["output"] is CodeOutput]
    assert all("assets" not in c for c in contexts)


def test_oversized_asset_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    import menumotion_api.planner.assets as module

    monkeypatch.setattr(module, "MAX_TRIANGLES", 100)
    result = run(
        two_scene_document(),
        AssetGateway([BLENDER_CODE]),
        build_asset=fake_build(),
        load_assets=lambda *a: {},
    )
    (record,) = result["storyboard"]["assets"]
    assert record["status"] == "failed" and "triangles" in record["reason"]


def test_build_exception_is_recorded_not_raised() -> None:
    def broken(request: Any, heartbeat: Any) -> BuildResult:
        raise ValueError("sandbox unavailable")

    result = run(
        two_scene_document(),
        AssetGateway([BLENDER_CODE]),
        build_asset=broken,
        load_assets=lambda *a: {},
    )
    (record,) = result["storyboard"]["assets"]
    assert record["status"] == "failed" and "sandbox unavailable" in record["reason"]


def test_assets_are_off_unless_routing_enables_them() -> None:
    gateway = AssetGateway([BLENDER_CODE])
    gateway.config = SimpleNamespace(reusable_assets=False)
    build = fake_build()
    result = run(two_scene_document(), gateway, build_asset=build)
    assert "assets" not in result["storyboard"] and build.calls == []


def test_xyz_conversion_states_no_bonds() -> None:
    atoms, bonds = parse_xyz("2\nH2\nH 0 0 0\nH 0.74 0 0\n")
    assert bonds == [] and atoms[1].x == pytest.approx(0.074)
    request = coordinate_build(
        "2\nH2\nH 0 0 0\nH 0.74 0 0\n", "xyz", asset_id="h2", subject="Hydrogen", evidence_id="e"
    )
    assert request.asset.missing == ["XYZ files state no bonds"]
    with pytest.raises(ValueError):
        parse_xyz("5\nshort\nH 0 0 0\n")


def test_asset_code_hash_matches_builder_validation() -> None:
    assert code_hash(ASSET_EXAMPLE).startswith("sha256:")


def test_subjects_match_varied_descriptions_from_a_real_plan() -> None:
    """2026-11-26 owner run: five Blender scenes each described the microtube differently,
    so whole-string matching never found the shared subject."""
    from menumotion_api.planner.assets import head_noun

    objects = {
        "s1": [
            "rolled-up metallic microtube with visible spiral wall seam",
            "stream of small oxygen bubbles behind the tube",
            "cluster of matte white spheres at the tube's front opening",
            "clear liquid volume with soft caustics",
        ],
        "s2": ["5–6 simplified microtubes in palette colours", "2D overlay text line 1: 'x'"],
        "s3": ["rolled microtube after curling", "rectangular permanent magnet below the liquid"],
        "s4": ["half-cut microtube with slightly conical bore", "oxygen bubble that grows"],
    }
    assert [head_noun(o) for o in objects["s1"]] == ["microtube", None, None, None]
    assert head_noun("growing sphere cluster at tube entrance") is None
    found = subjects(
        [{"id": k, "direction": {**DIRECTION, "objects": v}} for k, v in objects.items()]
    )
    assert found == [Subject("microtube", "microtube", ("s1", "s2", "s3", "s4"))]


def test_gateway_error_in_the_asset_step_never_blocks_scenes() -> None:
    class Raising(AssetGateway):
        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            if args[6] is AssetSpec:
                raise RuntimeError("provider transport failed")
            return super().run(*args, **kwargs)

    result = run(two_scene_document(), Raising([BLENDER_CODE]), build_asset=fake_build())
    assert "assets" not in result["storyboard"]
    assert all(s["generation"]["route"] == "generated" for s in result["storyboard"]["scenes"])
