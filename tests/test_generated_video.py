"""Generated rendering uses canned providers; source is never executed on the host."""

import hashlib
import io
import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Literal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_agent.adapters.blender_code import BlenderCodeAdapter
from menumotion_agent.adapters.blender_code_policy import check_blender_code
from menumotion_agent.adapters.code_policy import check_code, code_hash, style_advisories
from menumotion_agent.adapters.harness import RenderFailure
from menumotion_agent.adapters.manim_code import ManimCodeAdapter
from menumotion_agent.adapters.sdk import Chunk, cache_key
from menumotion_api.operation_control import OperationCancelled
from menumotion_api.planner import generated_video
from menumotion_api.planner.figure_analysis import image_input
from menumotion_api.planner.generated_video import (
    MAX_CODE_ATTEMPTS,
    STATIC_REPAIRS,
    CodeOutput,
    Inventory,
    StyleDirection,
    VisualQA,
    generate_video,
)
from PIL import Image
from scripts.check_local_revisions import fixture_document

from menumotion_specs.models import (
    CodeFallback,
    CodeScene,
    FigureTreatment,
    RenderSpec,
    SceneSpec,
    StyleGuide,
    Timing,
)

STYLE = StyleGuide(
    background="#101827",
    foreground="#ffffff",
    palette=["#38bdf8", "#f97316"],
    font="DejaVu Sans",
    direction="Layered geometry with deliberate reveals",
)
CODE = """from manim import *
class GeneratedScene(Scene):
    def construct(self):
        self.camera.background_color = "#101827"
        label = Text("Source", font="DejaVu Sans", color="#ffffff")
        self.play(FadeIn(label), run_time=1)
        self.wait(3)
"""
BLENDER_CODE = """palette_colour = "#38bdf8"
def build_scene(bpy, scene):
    material = bpy.data.materials.new("Material")
    material.diffuse_color = (0.22, 0.74, 0.86, 1.0)
    mesh = bpy.data.meshes.new("Mesh")
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    mesh.update()
    obj = bpy.data.objects.new("Object", mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(material)
    camera_data = bpy.data.cameras.new("Camera")
    camera = bpy.data.objects.new("Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0, 0, 5)
    scene.camera = camera
"""


def blender_payload(
    code: str = BLENDER_CODE, *, render_style: Literal["shaded", "realistic"] = "shaded"
) -> CodeScene:
    return CodeScene(
        adapter="blender_code",
        code=code,
        code_hash=code_hash(code),
        facts=["Source"],
        duration_s=4,
        style=STYLE,
        fallback=CodeFallback(
            adapter="blender",
            template="hero_object_closeup@1",
            params={"object": "tube_motor", "render_style": render_style},
        ),
        attempts=1,
        render_style=render_style,
    )


def payload(code: str = CODE) -> CodeScene:
    return CodeScene(
        code=code,
        code_hash=code_hash(code),
        facts=["Source"],
        duration_s=4,
        style=STYLE,
        fallback=CodeFallback(adapter="manim", template="title_card@1", params={"title": "Source"}),
        attempts=1,
    )


def document() -> dict[str, Any]:
    doc = fixture_document(uuid4())
    scene = doc["storyboard"]["scenes"][0]
    scene.update(
        title="Source",
        evidence_label="illustration",
        narration={"source": "script", "start": 0, "end": 4, "text": "Source"},
        visual={"adapter": "manim", "template": "title_card@1", "params": {"title": "Source"}},
        overlays=[],
    )
    doc["storyboard"]["scenes"] = [scene]
    return doc


def blender_document(*, render_style: str = "shaded") -> dict[str, Any]:
    doc = document()
    scene = doc["storyboard"]["scenes"][0]
    scene["visual"] = {
        "adapter": "blender",
        "template": "hero_object_closeup@1",
        "params": {"object": "tube_motor", "render_style": render_style},
    }
    return doc


class FakeGateway:
    def __init__(self, codes: list[str] | None = None, qa_failures: int = 0):
        self.codes = codes or [CODE]
        self.qa_failures = qa_failures
        self.calls: list[dict[str, Any]] = []
        self.code_calls = 0

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        context, output = args[5], args[6]
        self.calls.append(
            {"prompt": args[4], "context": deepcopy(context), "output": output, **kwargs}
        )
        if output is StyleGuide:
            result = STYLE.model_dump(mode="json")
        elif output is StyleDirection:
            result = {"direction": STYLE.direction}
        elif output is CodeOutput:
            result = {"code": self.codes[min(self.code_calls, len(self.codes) - 1)]}
            self.code_calls += 1
        elif output is Inventory:
            result = {
                "items": [
                    {
                        "id": context["figure_id"] + "-panel",
                        "figure_id": context["figure_id"],
                        "kind": "panel",
                        "description": "Source panel",
                    }
                ]
            }
        else:
            assert output is VisualQA
            failed = self.qa_failures > 0
            self.qa_failures -= 1
            result = {
                "passed": not failed,
                "issues": ["Overlapping labels"] if failed else [],
                "coverage": [
                    {"item_id": i["id"], "status": "shown", "reason": ""}
                    for i in context["figure_inventory"]
                ],
            }
        return {"id": str(uuid4()), "status": "succeeded", "result": result}


def frames() -> tuple[Any, ...]:
    output = io.BytesIO()
    Image.new("RGB", (64, 36), "navy").save(output, format="PNG")
    return tuple(image_input(output.getvalue(), f"sample-{i}") for i in range(4))


def store() -> MagicMock:
    fake = MagicMock()
    conn = fake.connection.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = None
    fake.put_artifact.side_effect = lambda project, raw, **kw: MagicMock(
        sha256="sha256:" + hashlib.sha256(raw).hexdigest()
    )
    return fake


def stored_inventory(fake: MagicMock, scene: dict[str, Any]) -> list[dict[str, Any]]:
    """The inventory a scene references, read back from the fake store's writes."""
    ref = scene["generation"]["inventory_ref"]
    for call in fake.put_artifact.call_args_list:
        raw = call.args[1]
        if call.kwargs.get("producer") == "figure-inventory-v1" and (
            ref["sha256"] == "sha256:" + hashlib.sha256(raw).hexdigest()
        ):
            items: list[dict[str, Any]] = json.loads(raw)
            return items
    raise AssertionError("inventory file was not stored")


# The repair loop still exists for when more attempts are allowed; these tests run it
# with three. The default is one attempt per scene (token plan 7.1).
REPAIR_ATTEMPTS = 3


@pytest.fixture
def repair_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(generated_video, "MAX_CODE_ATTEMPTS", REPAIR_ATTEMPTS)


def run(doc: dict[str, Any], gateway: FakeGateway, **kwargs: Any) -> dict[str, Any]:
    return generate_video(
        doc,
        store=kwargs.pop("store", store()),
        project=uuid4(),
        owner=uuid4(),
        gateway=gateway,  # type: ignore[arg-type]
        key="test",
        detailed=kwargs.pop("detailed", True),
        treatments=kwargs.pop("treatments", {}),
        assessments=kwargs.pop("assessments", [{"figure_id": "figure-1", "kind": "mechanism_2d"}]),
        render=kwargs.pop("render", lambda *_: frames()),
        **kwargs,
    )


def test_valid_source_policy_and_code_hash_cache_identity() -> None:
    assert check_code(payload()) == []
    adapter = ManimCodeAdapter()
    spec = RenderSpec(
        adapter=adapter.name,
        adapter_version=adapter.version,
        template="generated_manim@1",
        params=payload().model_dump(mode="json"),
        quality="preview",
        resolution=[640, 360],
        timing=Timing(fps=30, frames=30),
        inputs=[],
        alpha=False,
        seed=42,
    )
    assert adapter.validate(spec) == []
    assert len(adapter.plan(spec)) == 1
    changed = spec.model_copy(
        update={"params": payload(CODE.replace("wait(3)", "wait(2)")).model_dump(mode="json")}
    )
    assert spec.model_dump_json() != changed.model_dump_json()
    assert cache_key(spec, adapter.plan(spec)[0], adapter.version) != cache_key(
        changed, adapter.plan(changed)[0], adapter.version
    )
    assert check_code(payload().model_copy(update={"code_hash": "sha256:" + "0" * 64}))


@pytest.mark.parametrize(
    "replacement",
    [
        'open("/etc/passwd")',
        '__import__("os")',
        "self.__class__",
        'Text("98.7")',
        "Text(str(123))",
        'Text("Source" + " forged")',
        "NumberLine(include_numbers=True)",
        'exec("pass")',
        'np.load("file")',
        "self.add_coordinates()",
        'self.add(Axes().get_axis_labels("98.7", "999"))',
        'Circle = Text\n        self.add(Circle("98.7"))',
        'Circle = manim.Text\n        self.add(Circle("98.7"))',
        'Axes(axis_config={"include_numbers": True})',
        'NumberLine(**{"include_numbers": True})',
    ],
)
def test_unsafe_or_unsourced_source_is_rejected(replacement: str) -> None:
    assert check_code(payload(CODE.replace("self.wait(3)", replacement)))


@pytest.mark.parametrize(
    "prefix",
    [
        "import os\n",
        "from pathlib import Path\n",
        "import subprocess\n",
        "from manim import Text as Circle\n",
    ],
)
def test_banned_imports(prefix: str) -> None:
    assert check_code(payload(prefix + CODE))


@pytest.mark.parametrize(
    "body",
    [
        '        def construct(self):\n            self.set_color("#38bdf8")\n'
        "        Dot().add_updater(construct)",
        "        for i in range(10**9):\n            self.add(Dot())",
        "        self.add(Dot(arange(10**9)))",
        "        self.add(Dot(arange((-1)**0.5)))",
        "        self.add(Dot(arange(1/0)))",
        "        self.add(Dot(arange(" + "9" * 400 + ")))",
        "        self.add(Dot(arange(" + " + ".join(["1"] * 80) + ")))",
    ],
)
def test_helper_functions_and_unbounded_series_are_rejected(body: str) -> None:
    code = (
        "from manim import *\nclass GeneratedScene(Scene):\n"
        "    def construct(self):\n"
        '        self.camera.background_color = "#101827"\n' + body + "\n"
    )
    assert check_code(payload(code))


def test_generated_execution_is_refused_on_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MENUMOTION_RENDER_SANDBOX", raising=False)
    adapter = ManimCodeAdapter()
    spec = RenderSpec(
        adapter=adapter.name,
        adapter_version=adapter.version,
        template="generated_manim@1",
        params=payload().model_dump(mode="json"),
        quality="preview",
        resolution=[640, 360],
        timing=Timing(fps=30, frames=4),
        inputs=[],
        alpha=False,
        seed=42,
    )
    with pytest.raises(RenderFailure, match="offline render sandbox"):
        adapter.render(
            Chunk(spec=spec, start_frame=0, end_frame=4), tmp_path, tmp_path, lambda _: None
        )


def test_basic_has_no_model_calls_or_document_changes() -> None:
    gateway = FakeGateway()
    assert run({}, gateway, detailed=False) == {}
    assert not gateway.calls


def test_success_preserves_science_and_keeps_private_review_artifacts() -> None:
    doc = document()
    before = deepcopy(doc["storyboard"]["scenes"][0])
    fake = store()
    result = run(doc, FakeGateway(), store=fake)
    scene = result["storyboard"]["scenes"][0]
    assert scene["visual"]["adapter"] == "manim_code"
    for key in ["title", "sources", "narration", "overlays"]:
        assert scene[key] == before[key]
    assert scene["generation"]["route"] == "generated"
    history = scene["generation"]["history"]
    assert history[0]["outcome"] == "accepted" and len(history[0]["frames"]) == 4
    assert all(
        call.kwargs["classification"] == "private" for call in fake.put_artifact.call_args_list
    )
    assert scene["visual"]["params"]["fallback"] == {**before["visual"], "results_ref": None}


def test_one_code_attempt_per_scene_qa_findings_only_label_it() -> None:
    assert MAX_CODE_ATTEMPTS == 1
    gateway = FakeGateway(qa_failures=20)
    progress: list[str] = []
    scene = run(document(), gateway, progress=progress.append)["storyboard"]["scenes"][0]
    assert gateway.code_calls == 1
    assert len([c for c in gateway.calls if c["output"] is VisualQA]) == 1
    # QA findings no longer trigger a repair: the scene keeps its animation, labelled.
    assert scene["visual"]["adapter"] == "manim_code"
    assert scene["generation"]["review_status"] == "needs_review"
    assert [a["outcome"] for a in scene["generation"]["history"]] == ["qa_rejected"]
    # A first draft carries no empty repair fields, and progress has no "1 of 1".
    code = next(c for c in gateway.calls if c["output"] is CodeOutput)
    assert not {"previous_code", "repair_instruction", "previous_errors"} & set(code["context"])
    assert not any("attempt" in line for line in progress)


def test_static_failure_gets_one_code_repair_then_not_generated() -> None:
    """Owner, 2026-11-27: one code-only repair after a static rejection, then stop."""
    gateway = FakeGateway([CODE.replace('Text("Source"', 'Text("98.7"')])
    render = MagicMock(return_value=frames())
    progress: list[str] = []
    scene = run(document(), gateway, render=render, progress=progress.append)["storyboard"][
        "scenes"
    ][0]
    assert gateway.code_calls == 2 and render.call_count == 0
    assert [a["outcome"] for a in scene["generation"]["history"]] == [
        "static_rejected",
        "static_rejected",
    ]
    assert scene["generation"]["route"] == "fallback"
    assert any(i["code"] == "scene_not_generated" for i in scene["unresolved"])
    repair = [c for c in gateway.calls if c["output"] is CodeOutput][1]["context"]
    assert repair["previous_errors"] and "98.7" in repair["previous_code"]
    assert any("(code repair)" in line for line in progress)


def test_static_repair_that_passes_is_rendered_and_reviewed_once() -> None:
    gateway = FakeGateway([CODE.replace('Text("Source"', 'Text("98.7"'), CODE])
    render = MagicMock(return_value=frames())
    scene = run(document(), gateway, render=render)["storyboard"]["scenes"][0]
    assert [a["outcome"] for a in scene["generation"]["history"]] == [
        "static_rejected",
        "accepted",
    ]
    assert render.call_count == 1 and scene["visual"]["adapter"] == "manim_code"
    assert len([c for c in gateway.calls if c["output"] is VisualQA]) == 1


@pytest.mark.usefixtures("repair_attempts")
def test_static_failure_repairs_before_rendering() -> None:
    gateway = FakeGateway([CODE.replace('Text("Source"', 'Text("98.7"'), CODE])
    render = MagicMock(return_value=frames())
    scene = run(document(), gateway, render=render)["storyboard"]["scenes"][0]
    assert [a["outcome"] for a in scene["generation"]["history"]] == ["static_rejected", "accepted"]
    assert render.call_count == 1
    code_calls = [c for c in gateway.calls if c["output"] is CodeOutput]
    assert code_calls[1]["context"]["previous_errors"]


@pytest.mark.usefixtures("repair_attempts")
def test_qa_repairs_receive_candidate_code_frames_and_issues() -> None:
    gateway = FakeGateway(qa_failures=1)
    scene = run(document(), gateway)["storyboard"]["scenes"][0]
    code_calls = [call for call in gateway.calls if call["output"] is CodeOutput]
    repair = code_calls[1]
    assert repair["context"]["previous_code"] == CODE
    assert repair["context"]["previous_issues"] == ["Overlapping labels"]
    assert len(repair["images"]) == 4
    assert all(frame.name.startswith("repair-frame-") for frame in repair["images"])
    qa = [call for call in gateway.calls if call["output"] is VisualQA]
    # Small review (token plan 2.3): frames, facts and narration; no code, no skills.
    assert "code" not in qa[0]["context"]
    assert "skills" not in qa[0]
    assert len(qa[0]["images"]) <= 4
    assert qa[0]["context"]["narration"] == "Source"
    assert scene["generation"]["review_status"] == "passed"
    assert scene["generation"]["selected_attempt"] == 2
    assert all(attempt["source"] for attempt in scene["generation"]["history"])


@pytest.mark.usefixtures("repair_attempts")
def test_qa_exhaustion_keeps_renderable_animation_for_human_review() -> None:
    gateway = FakeGateway(qa_failures=20)
    scene = run(document(), gateway)["storyboard"]["scenes"][0]
    assert gateway.code_calls == REPAIR_ATTEMPTS
    assert scene["visual"]["adapter"] == "manim_code"
    assert scene["generation"]["route"] == "generated"
    assert scene["generation"]["review_status"] == "needs_review"
    assert scene["generation"]["reason"] == "Overlapping labels"
    assert scene["presentation"] == "manim"
    assert "manim" in scene["versions"]


@pytest.mark.usefixtures("repair_attempts")
def test_later_static_failures_do_not_replace_renderable_candidate() -> None:
    scene = run(document(), FakeGateway([CODE, "bad python!"], qa_failures=10))["storyboard"][
        "scenes"
    ][0]
    assert scene["visual"]["params"]["code"] == CODE
    assert scene["generation"]["selected_attempt"] == 1
    assert scene["generation"]["review_status"] == "needs_review"
    assert scene["generation"]["history"][-1]["outcome"] == "static_rejected"


@pytest.mark.usefixtures("repair_attempts")
def test_repairs_continue_from_best_candidate_when_later_versions_regress() -> None:
    class RegressionGateway(FakeGateway):
        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            result = super().run(*args, **kwargs)
            if args[6] is VisualQA:
                result["result"]["passed"] = False
                result["result"]["issues"] = (
                    ["Fix first object"] if self.code_calls == 1 else ["New overlap", "Lost object"]
                )
            return result

    codes = [CODE + f"\n# candidate {i}" for i in range(5)]
    gateway = RegressionGateway(codes)
    scene = run(document(), gateway)["storyboard"]["scenes"][0]
    assert scene["generation"]["selected_attempt"] == 1
    assert scene["visual"]["params"]["code"] == codes[0]
    calls = [call for call in gateway.calls if call["output"] is CodeOutput]
    assert calls[2]["context"]["previous_code"] == codes[0]


def test_full_animation_preview_is_retained_with_selected_candidate() -> None:
    from menumotion_api.planner.generated_video import ReviewRender

    fake = store()
    scene = run(
        document(),
        FakeGateway(),
        store=fake,
        render=lambda *_: ReviewRender(frames(), b"\x00\x00\x00\x18ftypisom"),
    )["storyboard"]["scenes"][0]
    assert scene["generation"]["preview"]
    assert scene["generation"]["history"][0]["preview"] == scene["generation"]["preview"]
    assert any(call.kwargs["mime"] == "video/mp4" for call in fake.put_artifact.call_args_list)


@pytest.mark.usefixtures("repair_attempts")
def test_render_and_qa_failure_repair_then_success() -> None:
    render = MagicMock(side_effect=[RuntimeError("Bad geometry"), frames(), frames()])
    scene = run(document(), FakeGateway(qa_failures=1), render=render)["storyboard"]["scenes"][0]
    assert [a["outcome"] for a in scene["generation"]["history"]] == [
        "render_failed",
        "qa_rejected",
        "accepted",
    ]


def test_exhaustion_falls_back_for_each_scene() -> None:
    doc = document()
    fallback = deepcopy(doc["storyboard"]["scenes"][0]["visual"])
    scene = run(doc, FakeGateway(["not valid python"]))["storyboard"]["scenes"][0]
    assert scene["generation"]["route"] == "fallback"
    assert scene["generation"]["attempts"] == MAX_CODE_ATTEMPTS + STATIC_REPAIRS
    # The template stays underneath for regeneration, but a Detailed scene is marked
    # "Not generated yet" and blocks Render (owner, 2026-11-20).
    assert scene["visual"] == {**fallback, "results_ref": None}
    assert [i["code"] for i in scene["unresolved"]] == ["scene_not_generated"]
    assert scene["unresolved"][0]["severity"] == "error"


def test_basic_exhaustion_keeps_the_fallback_without_blocking() -> None:
    doc = document()
    scene = run(doc, FakeGateway(["not valid python"]), detailed=False, treatments={})
    assert scene == doc  # Basic without Animate figures generates nothing


def test_success_after_not_generated_clears_the_marker() -> None:
    doc = run(document(), FakeGateway(["not valid python"]))
    assert doc["storyboard"]["scenes"][0]["unresolved"]
    doc = run(doc, FakeGateway())
    assert not any(
        i["code"] == "scene_not_generated" for i in doc["storyboard"]["scenes"][0]["unresolved"]
    )


def test_scoped_generation_leaves_sibling_scenes_untouched() -> None:
    doc = document()
    first = doc["storyboard"]["scenes"][0]
    sibling = deepcopy(first)
    sibling["id"] = "scene-2"
    sibling["narration"] = {**first["narration"], "start": 4, "end": 8}
    doc["storyboard"]["scenes"].append(sibling)
    before = deepcopy(sibling)
    run(doc, FakeGateway(), scene_ids={first["id"]})
    assert doc["storyboard"]["scenes"][1] == before


def test_owner_cancellation_is_never_swallowed_as_a_repair() -> None:
    with pytest.raises(OperationCancelled):
        run(
            document(), FakeGateway(), render=MagicMock(side_effect=OperationCancelled("cancelled"))
        )


def figure_doc() -> dict[str, Any]:
    doc = document()
    figure = {
        "id": "figure-1",
        "kind": "figure",
        "caption": "Source panel",
        "evidence_label": "illustration",
        "source": {
            "kind": "page",
            "artifact_hash": "sha256:" + "a" * 64,
            "page": 1,
            "quote": "Source panel",
        },
        "artifact": {"name": "figure-1", "sha256": "sha256:" + "a" * 64, "visibility": "private"},
    }
    doc["evidence"]["items"].append(figure)
    doc["storyboard"]["scenes"][0]["sources"].append(
        {"evidence_id": "figure-1", "anchor": figure["source"]}
    )
    return doc


def test_two_signal_figures_fall_back_to_both_original_images() -> None:
    from menumotion_agent.adapters.image_compare import Comparison, validate_plan
    from menumotion_api.figure_workflow import initial_workflow

    doc = figure_doc()
    first = next(i for i in doc["evidence"]["items"] if i["id"] == "figure-1")
    second = deepcopy(first)
    second["id"] = "figure-2"
    doc["evidence"]["items"].append(second)
    scene = doc["storyboard"]["scenes"][0]
    scene["sources"].append({"evidence_id": second["id"], "anchor": second["source"]})
    before = deepcopy(scene)
    treatments: dict[str, FigureTreatment] = {"figure-1": "animate", "figure-2": "animate"}
    assessments = [
        {"figure_id": identity, "kind": "signal", "renderer": "source_image", "reason": "Raster"}
        for identity in treatments
    ]
    gateway = FakeGateway()
    result = run(doc, gateway, treatments=treatments, assessments=assessments)
    scene = result["storyboard"]["scenes"][0]
    assert scene["generation"]["route"] == "fallback"
    assert scene["visual"]["template"] == "image_compare@1"
    comparison = Comparison.model_validate(scene["visual"]["params"])
    assert {comparison.figure_id, comparison.comparison_id} == set(treatments)
    for field in ("sources", "narration", "title"):
        assert scene[field] == before[field]
    spec = RenderSpec(
        adapter="manim",
        adapter_version="test",
        template="image_compare@1",
        params=scene["visual"]["params"],
        quality="preview",
        resolution=[640, 360],
        timing=Timing(fps=30, frames=60),
        inputs=[],
        alpha=False,
        seed=42,
    )
    assert not validate_plan(spec, scene["narration"]["text"])
    result = initial_workflow(result, treatments, assessments)
    proposals = result["storyboard"]["figure_workflow"]["proposals"]
    assert len(proposals) == 2
    assert all(p["readiness"] == "ready_for_review" for p in proposals)
    assert all(p["proposed_treatment"] == "animate_original" for p in proposals)
    assert not gateway.code_calls


def test_detailed_preserves_keep_original_choice() -> None:
    gateway = FakeGateway()
    doc = figure_doc()
    original = deepcopy(doc)
    assert run(doc, gateway, treatments={"figure-1": "original"}) == original
    assert not gateway.calls


def test_basic_recreation_uses_images_inventory_and_generated_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    fake = store()
    scene = run(
        figure_doc(), FakeGateway(), detailed=False, treatments={"figure-1": "animate"}, store=fake
    )["storyboard"]["scenes"][0]
    assert scene["visual"]["adapter"] == "manim_code"
    # Stored once outside the storyboard; neither the record nor the payload copies it.
    assert scene["generation"]["inventory"] == []
    assert len(stored_inventory(fake, scene)) == 1
    assert scene["visual"]["params"].get("inventory", []) == []
    assert scene["visual"]["params"].get("coverage", []) == []
    assert scene["generation"]["coverage"][0]["status"] == "shown"


def test_failed_recreation_uses_guided_original(monkeypatch: pytest.MonkeyPatch) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    scene = run(figure_doc(), FakeGateway(["bad python!"]), treatments={"figure-1": "animate"})[
        "storyboard"
    ]["scenes"][0]
    assert scene["generation"]["route"] == "fallback"
    assert scene["visual"]["template"] == "figure_callout@1"
    assert scene["visual"]["params"] == {"figure_id": "figure-1", "motion": "guided"}


def test_failed_inventory_allows_sibling_recreation(monkeypatch: pytest.MonkeyPatch) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    doc = figure_doc()
    first = doc["storyboard"]["scenes"][0]
    sibling = deepcopy(first)
    sibling["id"] = "scene-2"
    sibling["narration"] = {**first["narration"], "start": 4, "end": 8}
    doc["storyboard"]["scenes"].append(sibling)

    class CachingGateway(FakeGateway):
        def __init__(self) -> None:
            super().__init__()
            self.responses: dict[str, dict[str, Any]] = {}
            self.inventory_calls = 0

        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            key = args[2]
            if key in self.responses:
                return deepcopy(self.responses[key])
            result = super().run(*args, **kwargs)
            if args[6] is Inventory:
                self.inventory_calls += 1
                if self.inventory_calls == 1:
                    result = {
                        "id": str(uuid4()),
                        "status": "failed",
                        "message": "inventory unavailable",
                    }
            self.responses[key] = deepcopy(result)
            return result

    gateway = CachingGateway()
    scenes = run(doc, gateway, treatments={"figure-1": "animate"})["storyboard"]["scenes"]
    assert scenes[0]["generation"]["route"] == "fallback"
    assert scenes[1]["generation"]["route"] == "generated"
    assert gateway.inventory_calls == 2


def test_missing_data_recreation_is_preserved_as_original() -> None:
    gateway = FakeGateway()
    scene = run(
        figure_doc(),
        gateway,
        treatments={"figure-1": "animate"},
        assessments=[
            {"figure_id": "figure-1", "kind": "quantitative_plot", "needs_source_data": True}
        ],
    )["storyboard"]["scenes"][0]
    assert scene["generation"]["route"] == "fallback"
    assert scene["generation"]["attempts"] == 0
    assert gateway.code_calls == 0


def test_coverage_omission_without_reason_is_rejected() -> None:
    from pydantic import ValidationError

    from menumotion_specs.models import FigureCoverage

    with pytest.raises(ValidationError, match="reason"):
        FigureCoverage(item_id="item", status="omitted", reason="")


def test_regeneration_is_scoped_and_reviewable() -> None:
    from menumotion_api.change_requests import prepare_items
    from menumotion_api.change_rules import Target, choose, validate_item

    from menumotion_specs.models import EvidencePack

    doc = document()
    after_doc = run(deepcopy(doc), FakeGateway())
    before = doc["storyboard"]["scenes"][0]
    after = after_doc["storyboard"]["scenes"][0]
    target = Target(surface="video", item=before["id"])
    gateway = MagicMock()
    regenerate = MagicMock(return_value=after)
    proposals = prepare_items(
        doc,
        [{"target": target.model_dump(), "action": "regenerate", "text": "Regenerate"}],
        EvidencePack.model_validate(doc["evidence"]),
        [],
        gateway,
        uuid4(),
        uuid4(),
        "test",
        regenerate=regenerate,
    )
    assert proposals[0]["error"] is None
    assert not gateway.run.called
    assert doc["storyboard"]["scenes"][0] == before
    accepted = choose(doc, proposals, {0})
    validate_item(accepted, target)
    assert accepted["storyboard"]["scenes"][0]["visual"]["adapter"] == "manim_code"
    after["narration"]["text"] = "Forged claim"
    proposals = prepare_items(
        doc,
        [{"target": target.model_dump(), "action": "regenerate", "text": "Regenerate"}],
        EvidencePack.model_validate(doc["evidence"]),
        [],
        gateway,
        uuid4(),
        uuid4(),
        "test",
        regenerate=regenerate,
    )
    assert proposals[0]["error"] and proposals[0]["after"] is None


@pytest.mark.parametrize(
    ("source", "shown"), [("0.5", "5"), ("123", "23"), ("-5", "5"), ("1e-3", "3")]
)
def test_numeric_substrings_do_not_become_new_facts(source: str, shown: str) -> None:
    candidate = payload(CODE.replace('"Source"', f'"{shown}"')).model_copy(
        update={"facts": [source]}
    )
    assert any("numbers" in issue for issue in check_code(candidate))


def test_complete_numeric_tokens_remain_available() -> None:
    code = CODE.replace('"Source"', '"0.5"')
    assert (
        check_code(payload(code).model_copy(update={"facts": ["The measured value is 0.5."]})) == []
    )


def test_sandbox_process_errors_are_scene_failures() -> None:
    import subprocess

    render = MagicMock(side_effect=subprocess.TimeoutExpired("docker", 1))
    scene = run(document(), FakeGateway(), render=render)["storyboard"]["scenes"][0]
    assert scene["generation"]["route"] == "fallback"
    assert len(scene["generation"]["history"]) == MAX_CODE_ATTEMPTS
    assert scene["generation"]["history"][0]["outcome"] == "render_failed"


def test_regeneration_respects_numeric_conflicts_before_model_calls() -> None:
    from menumotion_api.change_requests import prepare_items

    from menumotion_specs.models import EvidencePack, Issue

    doc = document()
    target = {"surface": "video", "item": doc["storyboard"]["scenes"][0]["id"]}
    regenerate = MagicMock()
    result = prepare_items(
        doc,
        [{"target": target, "action": "regenerate", "text": "Regenerate"}],
        EvidencePack.model_validate(doc["evidence"]),
        [Issue(code="numeric_conflict", severity="error", message="Conflict")],
        MagicMock(),
        uuid4(),
        uuid4(),
        "test",
        regenerate=regenerate,
    )
    assert result[0]["error"] == "Target has an unresolved numeric conflict"
    assert not regenerate.called


def test_gateway_keys_support_punctuation_and_long_contract_ids() -> None:
    import re

    from menumotion_api.planner.generated_video import stage_key

    key = stage_key("base:" + "a" * 128, "code", "scene.01:" + "b" * 100, 4)
    assert len(key) <= 128 and re.fullmatch(r"[a-zA-Z0-9_-]+", key)
    assert key != stage_key("base:" + "a" * 128, "code", "scene.02:" + "b" * 100, 4)


def test_independent_figure_inventory_ids_are_namespaced(monkeypatch: pytest.MonkeyPatch) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0], frames()[1]))
    doc = figure_doc()
    other = deepcopy(doc["evidence"]["items"][-1])
    other["id"] = "figure-2"
    doc["evidence"]["items"].append(other)
    doc["storyboard"]["scenes"][0]["sources"].append(
        {"evidence_id": "figure-2", "anchor": other["source"]}
    )

    class SharedIDsGateway(FakeGateway):
        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            result = super().run(*args, **kwargs)
            if args[6] is Inventory:
                result["result"]["items"][0]["id"] = "panel-a"
            return result

    fake = store()
    result = run(
        doc,
        SharedIDsGateway(),
        store=fake,
        treatments={"figure-1": "animate", "figure-2": "animate"},
        assessments=[{"figure_id": f"figure-{i}", "kind": "mechanism_2d"} for i in (1, 2)],
    )
    scene = result["storyboard"]["scenes"][0]
    assert scene["generation"]["route"] == "generated"
    assert len({item["id"] for item in stored_inventory(fake, scene)}) == 2


def test_generated_facts_require_bound_citations() -> None:
    from menumotion_api.planner.generated_video import locked_facts

    from menumotion_specs.models import EvidencePack, SceneSpec

    doc = document()
    raw = doc["storyboard"]["scenes"][0]
    pack = EvidencePack.model_validate(doc["evidence"])
    raw["sources"] = []
    with pytest.raises(ValueError, match="citations"):
        locked_facts(SceneSpec.model_validate(raw), pack)


def test_damaged_source_text_is_withheld_from_labels_without_breaking_history() -> None:
    from menumotion_api.planner.generated_video import (
        damaged_text,
        facts_match,
        locked_facts,
        withheld_facts,
    )

    from menumotion_specs.models import EvidencePack, SceneSpec

    damaged = "a decrease of the speed from 80 to 18 mm \x01 s \ufffd1 occurred"
    assert damaged_text(damaged)
    assert not damaged_text("80 \u00b5m s\u207b\u00b9 at 18 \u00b0C\nline two")
    doc = document()
    raw = doc["storyboard"]["scenes"][0]
    cited = {ref["evidence_id"] for ref in raw["sources"]}
    item = next(i for i in doc["evidence"]["items"] if i["id"] in cited)
    key = next(k for k in ("statement", "caption", "expression") if item.get(k))
    item[key] = damaged
    pack = EvidencePack.model_validate(doc["evidence"])
    scene = SceneSpec.model_validate(raw)
    current = locked_facts(scene, pack)
    legacy = locked_facts(scene, pack, withhold_damaged=False)
    assert damaged not in current and damaged in legacy
    assert current[:2] == [scene.title, scene.narration.text]  # Never empty.
    assert withheld_facts(scene, pack) == 1
    # Scenes generated before this change keep matching their locked facts.
    assert facts_match(legacy, scene, pack) and facts_match(current, scene, pack)
    assert not facts_match([*current, "other"], scene, pack)


def test_scene_inventory_keys_do_not_collide_with_colon_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    doc = figure_doc()
    figure = doc["evidence"]["items"][-1]
    figure["id"] = "fig:a"
    other = deepcopy(figure)
    other["id"] = "fig"
    doc["evidence"]["items"].append(other)
    first = doc["storyboard"]["scenes"][0]
    first["id"] = "b"
    first["sources"] = [{"evidence_id": "fig:a", "anchor": figure["source"]}]
    second = deepcopy(first)
    second.update(id="a:b", sources=[{"evidence_id": "fig", "anchor": other["source"]}])
    second["narration"].update(start=4, end=8)
    doc["storyboard"]["scenes"].append(second)

    class UniqueInventoryGateway(FakeGateway):
        def __init__(self) -> None:
            super().__init__()
            self.keys: set[str] = set()

        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            if args[6] is Inventory:
                assert args[2] not in self.keys
                self.keys.add(args[2])
            return super().run(*args, **kwargs)

    result = run(
        doc,
        UniqueInventoryGateway(),
        treatments={"fig:a": "animate", "fig": "animate"},
        assessments=[{"figure_id": name, "kind": "mechanism_2d"} for name in ("fig:a", "fig")],
    )
    assert all(s["generation"]["route"] == "generated" for s in result["storyboard"]["scenes"])


def test_blender_source_policy_and_route_identity() -> None:
    payload = blender_payload()
    assert check_blender_code(payload) == []
    adapter = BlenderCodeAdapter()
    spec = RenderSpec(
        adapter=adapter.name,
        adapter_version=adapter.version,
        template="generated_blender@1",
        params=payload.model_dump(mode="json"),
        quality="preview",
        resolution=[640, 360],
        timing=Timing(fps=30, frames=30),
        inputs=[],
        alpha=False,
        seed=42,
    )
    assert adapter.validate(spec) == []
    assert len(adapter.plan(spec)) == 1
    final = spec.model_copy(
        update={
            "quality": "final",
            "resolution": [1920, 1080],
            "timing": Timing(fps=30, frames=60),
            "params": blender_payload(render_style="realistic").model_dump(mode="json"),
        }
    )
    assert len(adapter.plan(final)) == 60
    changed = spec.model_copy(
        update={
            "params": blender_payload(BLENDER_CODE.replace("(1, 0, 0)", "(2, 0, 0)")).model_dump(
                mode="json"
            )
        }
    )
    assert cache_key(spec, adapter.plan(spec)[0], adapter.version) != cache_key(
        changed, adapter.plan(changed)[0], adapter.version
    )


@pytest.mark.parametrize(
    "replacement",
    [
        "import os\n",
        'scene.render.engine = "CYCLES"\n    scene.camera = camera',
        "scene.cycles.samples = 100\n    scene.camera = camera",
        "bpy.ops.render.render(write_still=True)\n    scene.camera = camera",
        "bpy.ops.wm.save_as_mainfile(filepath='/tmp/a.blend')\n    scene.camera = camera",
        "def helper():\n        return 1\n    scene.camera = camera",
        "for i in range(10**9):\n        pass\n    scene.camera = camera",
        "",
    ],
)
def test_unsafe_blender_source_is_rejected(replacement: str) -> None:
    code = (
        replacement
        if replacement.startswith("import ")
        else BLENDER_CODE.replace("    scene.camera = camera\n", replacement)
    )
    assert check_blender_code(blender_payload(code))


def test_blender_route_preserves_realistic_style() -> None:
    gateway = FakeGateway([BLENDER_CODE])
    result = run(blender_document(render_style="realistic"), gateway)
    scene = result["storyboard"]["scenes"][0]
    assert scene["visual"]["adapter"] == "blender_code"
    assert scene["visual"]["template"] == "generated_blender@1"
    assert scene["visual"]["params"]["render_style"] == "realistic"
    assert scene["visual"]["params"]["fallback"]["params"]["render_style"] == "realistic"
    code_calls = [c for c in gateway.calls if c["output"] is CodeOutput]
    assert code_calls[0]["context"]["render_style"] == "realistic"
    prompt = code_calls[0]["prompt"]
    assert prompt.version == "generated-blender-v9-node-remove"
    # 2026-11-21: the checker's rules are stated up front (one attempt, no repair).
    for rule in ("no nested or helper functions", "**kwargs", "never read or change scene.world"):
        assert rule in prompt.system


def test_blender_syntax_guide_matches_checker_and_example_passes() -> None:
    from menumotion_agent.adapters import blender_code_policy as policy
    from menumotion_api.planner.generated_video import (
        BLENDER_CODE_PROMPT,
        BLENDER_EXAMPLE,
        blender_syntax_guide,
    )

    guide = blender_syntax_guide()
    assert guide in BLENDER_CODE_PROMPT.system
    # Every name the guide lists comes from the checker's sets, in full.
    assert "|".join(sorted(policy.DATA_COLLECTIONS)) in guide
    assert "|".join(sorted(policy.SHADER_NODES)) in guide
    assert "|".join(sorted(policy.TRANSFORMS)) in guide
    assert "|".join(sorted(policy.SPLINE_TYPES)) in guide
    for name in policy.RANDOM_CALLS:
        assert f"random.{name}(" in guide
    primitives = sorted(
        c.removeprefix("primitive_").removesuffix("_add")
        for c in policy.CALLS
        if c.startswith("primitive_")
    )
    assert "primitive_<" + "|".join(primitives) + ">_add" in guide
    # The example is real supported code, not prose: the checker accepts it as is.
    assert check_blender_code(blender_payload(BLENDER_EXAMPLE)) == []
    # The seeded-generator rule is one sentence again (batch 5 split it).
    assert "for seeded placement; never alias or modify the seeded generator." in guide


def test_blender_allows_clearing_material_nodes_and_lerp() -> None:
    """2026-11-27 owner run: s5 cleared default material nodes with nodes.remove and
    s1 used Vector.lerp; both are harmless but were refused."""
    nodes = BLENDER_CODE.replace(
        "    mesh = bpy.data.meshes.new",
        "    material.use_nodes = True\n"
        "    tree = material.node_tree\n"
        "    for old in list(tree.nodes):\n"
        "        tree.nodes.remove(old)\n"
        "    tree.nodes.new('ShaderNodeOutputMaterial')\n"
        "    middle = Vector((0, 0, 0)).lerp(Vector((1, 0, 0)), 0.5)\n"
        "    mesh = bpy.data.meshes.new",
    )
    assert check_blender_code(blender_payload(nodes)) == []
    removed = BLENDER_CODE.replace(
        "    scene.camera = camera", "    scene.camera = camera\n    bpy.data.objects.remove(obj)"
    )
    assert "Call is outside the geometry allowlist: remove" in check_blender_code(
        blender_payload(removed)
    )


def test_blender_capability_preflight_names_gaps_without_blocking() -> None:
    from menumotion_api.planner.capabilities import CAPABILITY_LIMIT, blender_gaps

    assert [g["id"] for g in blender_gaps(["Thin films roll up into tubes", "bubbles"])] == [
        "deformation"
    ]
    assert [g["id"] for g in blender_gaps(["A cutaway shows fluid flow; walls fade"])] == [
        "simulation",
        "material_animation",
        "boolean_cutaway",
    ]
    assert blender_gaps(["Camera orbits the tube; bubbles rise as spheres"]) == []

    doc = blender_document()
    doc["storyboard"]["scenes"][0]["direction"] = {
        "renderer": "blender_workbench",
        "renderer_reason": "Spatial tube geometry.",
        "three_d_fit": 3,
        "visual_intent": "A flat film rolls up into a tube.",
        "objects": ["film", "tube"],
        "motion": "The film curls into a tube, then moves forward.",
        "camera": "Slow orbit.",
    }
    gateway = FakeGateway([BLENDER_CODE])
    scene = run(doc, gateway)["storyboard"]["scenes"][0]
    context = next(c for c in gateway.calls if c["output"] is CodeOutput)["context"]
    assert [g["id"] for g in context["capability_limits"]] == ["deformation"]
    issue = next(i for i in scene["unresolved"] if i["code"] == CAPABILITY_LIMIT)
    assert issue["severity"] == "info" and "deformation" in issue["message"]
    assert scene["generation"]["route"] == "generated"  # Advisory only.

    plain = FakeGateway([BLENDER_CODE])
    scene = run(blender_document(), plain)["storyboard"]["scenes"][0]
    assert (
        "capability_limits"
        not in next(c for c in plain.calls if c["output"] is CodeOutput)["context"]
    )
    assert all(i["code"] != CAPABILITY_LIMIT for i in scene.get("unresolved", []))


def test_blender_route_falls_back_with_realistic_style() -> None:
    doc = blender_document(render_style="realistic")
    fallback = deepcopy(doc["storyboard"]["scenes"][0]["visual"])
    scene = run(doc, FakeGateway(["bad python!"]))["storyboard"]["scenes"][0]
    assert scene["generation"]["route"] == "fallback"
    assert scene["visual"] == {**fallback, "results_ref": None}


@pytest.mark.parametrize(
    "extra",
    [
        '    label = bpy.data.curves.new("Label", type="FONT")\n    label.body = "98.7"',
        '    label = bpy.data.curves.new("Label", type="FONT")\n    label.body = str(98.7)',
        '    output = scene.node_tree.nodes.new("CompositorNodeOutputFile")\n'
        '    output.base_path = "/output/extra"',
        '    nodes = scene.node_tree.nodes\n    output = nodes.new("CompositorNodeOutputFile")',
        "    bpy.ops.mesh.primitive_uv_sphere_add(segments=1000000000, ring_count=1000000000)",
        '    camera.keyframe_insert(data_path="render.engine", frame=1)',
    ],
)
def test_blender_text_output_and_geometry_guards(extra: str) -> None:
    assert check_blender_code(blender_payload(BLENDER_CODE + extra + "\n"))


def test_blender_sourced_text_and_transform_keyframes_are_allowed() -> None:
    code = (
        BLENDER_CODE
        + """    label = bpy.data.curves.new("Label", type="FONT")
    label.body = "Source"
    camera.keyframe_insert(data_path="location", frame=1)
    for i in range(-3, 4):
        bpy.ops.mesh.primitive_cube_add(location=(i, 0, 0))
"""
    )
    assert check_blender_code(blender_payload(code)) == []


def test_blender_recreation_falls_back_to_source_image(monkeypatch: pytest.MonkeyPatch) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    doc = figure_doc()
    doc["storyboard"]["scenes"][0]["visual"] = blender_document()["storyboard"]["scenes"][0][
        "visual"
    ]
    scene = run(doc, FakeGateway(["invalid python!"]), treatments={"figure-1": "animate"})[
        "storyboard"
    ]["scenes"][0]
    assert scene["generation"]["adapter"] == "blender_code"
    assert scene["visual"]["adapter"] == "manim"
    assert scene["visual"]["template"] == "figure_callout@1"
    assert scene["visual"]["params"] == {"figure_id": "figure-1", "motion": "guided"}


def test_blender_code_can_keep_a_manim_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    doc = figure_doc()
    doc["storyboard"]["scenes"][0]["visual"] = blender_document()["storyboard"]["scenes"][0][
        "visual"
    ]
    scene = run(doc, FakeGateway([BLENDER_CODE]), treatments={"figure-1": "animate"})["storyboard"][
        "scenes"
    ][0]
    assert scene["visual"]["adapter"] == "blender_code"
    payload = CodeScene.model_validate(scene["visual"]["params"])
    assert payload.adapter == "blender_code" and payload.fallback.adapter == "manim"
    assert module.generated_route(payload.adapter).adapter == "blender_code"
    assert module.check_generated_code(payload) == []


def test_spatial_assessment_can_select_blender_with_source_image_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    scene = run(
        figure_doc(),
        FakeGateway([BLENDER_CODE]),
        treatments={"figure-1": "animate"},
        assessments=[{"figure_id": "figure-1", "kind": "spatial_3d", "renderer": "blender"}],
    )["storyboard"]["scenes"][0]
    assert scene["visual"]["adapter"] == "blender_code"
    assert scene["visual"]["params"]["fallback"]["template"] == "figure_callout@1"


@pytest.mark.usefixtures("repair_attempts")
def test_blender_regeneration_preserves_renderer_after_figure_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.planner.generated_video as module

    monkeypatch.setattr(module, "source_images", lambda *a: (frames()[0],))
    assessments = [{"figure_id": "figure-1", "kind": "spatial_3d", "renderer": "blender"}]
    doc = run(
        figure_doc(),
        FakeGateway(["bad python!"]),
        treatments={"figure-1": "animate"},
        assessments=assessments,
    )
    doc["storyboard"]["figure_workflow"] = {
        "choices": {"figure-1": "animate"},
        "assessments": assessments,
    }
    original_generate = module.generate_video

    def generate_with_fake_render(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return original_generate(*args, **kwargs, render=lambda *_: frames())

    monkeypatch.setattr(module, "generate_video", generate_with_fake_render)
    before = doc["storyboard"]["scenes"][0]
    messages: list[str] = []
    after = module.regenerate_scene(
        doc,
        before["id"],
        "Regenerate",
        store=store(),
        project=uuid4(),
        owner=uuid4(),
        gateway=FakeGateway([BLENDER_CODE]),  # type: ignore[arg-type]
        key="regenerate",
        progress=messages.append,
    )
    assert messages and all(m.startswith("Custom animation 1 of 1,") for m in messages)
    assert messages[-1].endswith("accepted on attempt 1")
    assert after["visual"]["adapter"] == "blender_code"
    assert after["narration"] == before["narration"]
    assert after["sources"] == before["sources"]


def test_blender_policy_accepts_shader_links_palette_helper_and_positional_keyframes() -> None:
    code = (
        BLENDER_CODE
        + """    material.use_nodes = True
    nodes = material.node_tree.nodes
    glow = nodes.new("ShaderNodeEmission")
    glow.inputs["Color"].default_value = colour("#38bdf8")
    links = material.node_tree.links
    links.new(glow.outputs[0], nodes.get("Material Output").inputs[0])
    material.node_tree.links.new(glow.outputs[0], nodes.get("Material Output").inputs[0])
    camera.keyframe_insert("location", frame=1)
"""
    )
    assert check_blender_code(blender_payload(code)) == []


@pytest.mark.parametrize(
    "extra",
    [
        '    label = bpy.data.curves.new("Label", type="FONT")\n    label.body, other = "98.7", 1',
        '    camera.keyframe_insert("render", -1, 1)',
        "    colour = 1",
    ],
)
def test_blender_policy_rejects_unpacked_text_and_rebinding_helpers(extra: str) -> None:
    assert check_blender_code(blender_payload(BLENDER_CODE + extra + "\n"))


def test_blender_regeneration_keeps_latest_realistic_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import menumotion_api.planner.generated_video as module

    doc = run(blender_document(render_style="shaded"), FakeGateway([BLENDER_CODE]))
    scene = doc["storyboard"]["scenes"][0]
    assert scene["visual"]["adapter"] == "blender_code"
    # The storyboard switch edits the generated payload only, not its fallback.
    scene["visual"]["params"]["render_style"] = "realistic"
    original_generate = module.generate_video

    def generate_with_fake_render(*args: Any, **kwargs: Any) -> dict[str, Any]:
        return original_generate(*args, **kwargs, render=lambda *_: frames())

    monkeypatch.setattr(module, "generate_video", generate_with_fake_render)
    gateway = FakeGateway([BLENDER_CODE])
    after = module.regenerate_scene(
        doc,
        scene["id"],
        "Regenerate",
        store=store(),
        project=uuid4(),
        owner=uuid4(),
        gateway=gateway,  # type: ignore[arg-type]
        key="regenerate-style",
    )
    assert after["visual"]["params"]["render_style"] == "realistic"
    assert after["visual"]["params"]["fallback"]["params"]["render_style"] == "realistic"
    code_calls = [c for c in gateway.calls if c["output"] is CodeOutput]
    assert code_calls[0]["context"]["render_style"] == "realistic"


def test_font_differences_are_advisory_including_computed_and_rebound_names() -> None:
    constant = CODE.replace(
        "    def construct(self):\n",
        '    def construct(self):\n        FONT = "DejaVu Sans"\n',
    ).replace('font="DejaVu Sans"', "font=FONT")
    assert check_code(payload(constant)) == []
    assert style_advisories(payload(constant)) == []
    rebound = constant.replace(
        '        FONT = "DejaVu Sans"\n',
        '        FONT = "DejaVu Sans"\n        FONT = "Comic Sans"\n',
    )
    computed = constant.replace('FONT = "DejaVu Sans"', 'FONT = "DejaVu" + " Sans"')
    wrong = constant.replace('FONT = "DejaVu Sans"', 'FONT = "Other"')
    for code in (rebound, computed, wrong):
        assert not check_code(payload(code))
        assert any("font" in note for note in style_advisories(payload(code)))


def test_style_differences_do_not_trigger_retries_or_fallback() -> None:
    class StyleGateway(FakeGateway):
        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            result = super().run(*args, **kwargs)
            if args[6] is VisualQA:
                result["result"]["style_notes"] = ["The aesthetic differs from the suggestion"]
            return result

    code = (
        CODE.replace('font="DejaVu Sans"', 'font="Other"')
        .replace('color="#ffffff"', 'color="#112233"')
        .replace('background_color = "#101827"', 'background_color = "#445566"')
    )
    assert not check_code(payload(code))
    gateway = StyleGateway([code])
    scene = run(document(), gateway)["storyboard"]["scenes"][0]
    record = scene["generation"]
    assert record["route"] == "generated" and record["attempts"] == 1
    assert record["history"][0]["outcome"] == "accepted"
    assert gateway.code_calls == 1
    assert any("font" in note for note in record["qa_notes"])
    assert any("colours" in note for note in record["qa_notes"])
    assert any("background" in note for note in record["qa_notes"])
    assert any("aesthetic" in note for note in record["qa_notes"])


def test_missing_background_assignment_is_only_a_style_note() -> None:
    code = CODE.replace('        self.camera.background_color = "#101827"\n', "")
    assert not check_code(payload(code))
    assert any("background" in note for note in style_advisories(payload(code)))


def test_blender_colours_are_not_restricted_to_suggested_palette() -> None:
    from menumotion_agent.adapters.generated_blender_scene import colour

    code = BLENDER_CODE.replace('"#38bdf8"', '"#abcdef"')
    assert not check_blender_code(blender_payload(code))
    assert style_advisories(blender_payload(code))
    assert not check_blender_code(blender_payload(BLENDER_CODE.split("\n", 1)[1]))
    assert colour("#FF0000") == (1.0, 0.0, 0.0, 1.0)
    with pytest.raises(ValueError):
        colour("#nothex")


def test_failed_style_generation_does_not_block_animation() -> None:
    class NoStyleGateway(FakeGateway):
        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            if args[6] is StyleDirection:
                return {"id": str(uuid4()), "status": "failed"}
            return super().run(*args, **kwargs)

    gateway = NoStyleGateway()
    scene = run(document(), gateway)["storyboard"]["scenes"][0]
    assert scene["generation"]["route"] == "generated"
    assert scene["generation"]["attempts"] == 1
    assert any("default direction" in note for note in scene["generation"]["qa_notes"])


def test_provider_failure_is_not_mislabeled_as_structured_output() -> None:
    class UnavailableGateway(FakeGateway):
        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            if args[6] is CodeOutput:
                return {
                    "id": str(uuid4()),
                    "status": "failed",
                    "message": "The model service was unavailable",
                }
            return super().run(*args, **kwargs)

    scene = run(document(), UnavailableGateway())["storyboard"]["scenes"][0]
    assert "model service was unavailable" in scene["generation"]["reason"]
    assert "structured-output" not in scene["generation"]["reason"]


@pytest.mark.usefixtures("repair_attempts")
def test_progress_names_scene_step_and_retry_reason() -> None:
    messages: list[str] = []
    run(document(), FakeGateway(["bad python!", CODE]), progress=messages.append)
    assert any(m.startswith("Designing the visual style") for m in messages)
    assert any(
        m.startswith("Custom animation 1 of 1,")
        and "the code failed checks (attempt 1 of 3)" in m
        and m.endswith("; repairing the best candidate")
        for m in messages
    )
    assert any("rendering preview frames (attempt 2 of 3)" in m for m in messages)
    assert any("reviewing the preview frames (attempt 2 of 3)" in m for m in messages)
    assert messages[-1].endswith("accepted on attempt 2")
    assert all(len(m) <= 300 for m in messages)


def test_storyboard_samples_one_frame_per_five_seconds_and_caps_review_images() -> None:
    from menumotion_agent.adapters.layout import storyboard_frames, storyboard_times
    from menumotion_api.planner.generated_video import MAX_IMAGES, spread

    assert [storyboard_frames(s) for s in (3, 5, 20, 21, 600)] == [1, 1, 4, 5, 32]
    # Middle of each equal window, so edge fades are never the sampled frame.
    assert storyboard_times(20, 4) == [2.5, 7.5, 12.5, 17.5]
    sampled = tuple(frames()[0].model_copy(update={"name": f"f{i}"}) for i in range(12))
    picked = spread(sampled, MAX_IMAGES)
    assert len(picked) == MAX_IMAGES and picked[0].name == "f0" and picked[-1].name == "f11"
    assert spread(sampled[:3], MAX_IMAGES) == sampled[:3]
    assert spread(sampled, 0) == ()


def test_detailed_generates_every_scene_except_kept_figures_and_data_charts() -> None:
    doc = document()
    scene = doc["storyboard"]["scenes"][0]
    # Owner, 2026-11-20: not only illustrations; a model-output scene is generated too.
    scene["evidence_label"] = "model_output"
    assert (
        run(deepcopy(doc), FakeGateway())["storyboard"]["scenes"][0]["visual"]["adapter"]
        == "manim_code"
    )
    for treatment in ("original", "enhance", "exclude"):
        kept = figure_doc()
        assert run(deepcopy(kept), FakeGateway(), treatments={"figure-1": treatment}) == kept
    chart = deepcopy(doc)
    chart["storyboard"]["scenes"][0]["visual"] = {
        "adapter": "matplotlib",
        "template": "line_chart@1",
        "params": {},
    }
    gateway = FakeGateway()
    assert run(deepcopy(chart), gateway) == chart and not gateway.calls


@pytest.mark.usefixtures("repair_attempts")
def test_long_scene_records_a_compact_valid_history() -> None:
    # 2026-11-20: a 26 s scene rendered six storyboard frames and the history's
    # four-frame limit rejected the whole scene. Keep four, evenly spaced.
    six = tuple(frames()[0].model_copy(update={"name": f"sample-{i}"}) for i in range(6))
    fake = store()
    scene = run(document(), FakeGateway(["bad python!", CODE]), store=fake, render=lambda *_: six)[
        "storyboard"
    ]["scenes"][0]
    SceneSpec.model_validate(scene)
    history = scene["generation"]["history"]
    assert scene["generation"]["route"] == "generated"
    assert all(len(attempt["frames"]) <= 4 for attempt in history)
    assert any(len(attempt["frames"]) == 4 for attempt in history)
    assert all(
        len(attempt["issues"]) <= 3 and all(len(i) <= 300 for i in attempt["issues"])
        for attempt in history
    )


@pytest.mark.parametrize(
    "extra",
    [
        (
            "    bpy.ops.mesh.primitive_cube_add(size=1)\n"
            "    cube = bpy.context.object\n"
            '    camera_data.type = "ORTHO"'
        ),
        (
            "    cube_x = random.uniform(-1, 1)\n"
            "    cube_y = random.random()\n"
            "    obj.location = (cube_x, cube_y, 0)"
        ),
        (
            '    label_text = "Source"\n'
            '    label = bpy.data.curves.new("Label", type="FONT")\n'
            "    label.body = label_text"
        ),
        (
            '    labels = ("Source", "Source")\n'
            '    label = bpy.data.curves.new("Label", type="FONT")\n'
            "    for text in labels:\n"
            "        label.body = text"
        ),
        "    cross = obj\n    dot = camera\n    dot.location = cross.location",
        (
            '    label = bpy.data.curves.new("Label", type="FONT")\n'
            '    for text, parent in [("Source", obj)]:\n'
            "        label.body = text"
        ),
        (
            "    curves = bpy.data.curves\n"
            '    path = curves.new("Path", type="CURVE")\n'
            '    spline = path.splines.new(type="POLY")'
        ),
    ],
)
def test_blender_policy_supports_microbot_generation_patterns(extra: str) -> None:
    assert check_blender_code(blender_payload(BLENDER_CODE + extra + "\n")) == []


@pytest.mark.parametrize(
    "extra",
    [
        "    dot = camera\n    dot()",
        "    range = camera",
        "    sampler = random\n    sampler.uniform = colour",
        (
            '    label = bpy.data.curves.new("Label", type="FONT")\n'
            '    for text, parent in [("98.7", obj)]:\n'
            "        label.body = text"
        ),
        "    result = object()",
        "    result = type(camera)",
        "    result = camera.__class__",
        '    result = getattr(camera, "type")',
        "    result = random.SystemRandom()",
        "    result = camera.uniform(0, 1)",
        "    sampler = random.uniform\n    result = sampler(0, 1)",
        "    random.uniform = colour",
        "    random = camera",
        (
            '    label_text = "Source"\n'
            '    label_text = "98.7"\n'
            '    label = bpy.data.curves.new("Label", type="FONT")\n'
            "    label.body = label_text"
        ),
        (
            '    labels = ["Source"]\n'
            '    labels.append("98.7")\n'
            '    label = bpy.data.curves.new("Label", type="FONT")\n'
            "    label.body = labels[0]"
        ),
        (
            '    path = bpy.data.curves.new("Path", type="CURVE")\n'
            '    path.splines.new(type="Unknown")'
        ),
    ],
)
def test_blender_policy_preserves_guards_for_supported_patterns(extra: str) -> None:
    assert check_blender_code(blender_payload(BLENDER_CODE + extra + "\n"))


def test_owner_run_checker_gaps_are_closed_without_loosening_render_settings() -> None:
    """2026-11-26 owner run: three static rejections were checker gaps, not rule breaks."""
    camera_line = "    scene.camera = camera\n"
    # s4: a local list named `cycles` (bubble cycles) is not scene.cycles.
    local = BLENDER_CODE.replace(
        camera_line, "    cycles = [(30, 75), (128, 146)]\n    start = cycles[0][0]\n" + camera_line
    )
    assert check_blender_code(blender_payload(local)) == []
    for unsafe in ("    scene.cycles.samples = 1\n", "    settings = scene.cycles\n"):
        assert check_blender_code(
            blender_payload(BLENDER_CODE.replace(camera_line, unsafe + camera_line))
        )
    # s1: inverse trigonometry for points on a sphere.
    sphere = BLENDER_CODE.replace(
        camera_line,
        "    ph = math.acos(random.uniform(-1, 1))\n    th = math.atan2(1.0, 2.0)\n" + camera_line,
    )
    assert check_blender_code(blender_payload(sphere)) == []
    # s6b: standard Manim animation and dashed outline classes.
    from menumotion_agent.adapters.code_policy import CALLS

    assert {"Rotate", "DashedVMobject", "arccos", "arctan2"} <= CALLS


@pytest.mark.parametrize(
    ("config", "allowed"),
    [
        ('{"color": FG, "include_ticks": False, "stroke_width": 2}', True),
        ('{"color": "#ffffff", "tick_size": 0.05}', True),
        ('{"color": FG, "include_numbers": True}', False),
        ('{"color": ManimColor("#ffffff")}', False),
        ("{**extra}", False),
        ("settings", False),
    ],
)
def test_axis_configuration_allows_named_colours_but_never_numbers(
    config: str, allowed: bool
) -> None:
    """2026-11-26 owner run (s5): a colour constant made the axis config "non-literal"."""
    code = CODE.replace(
        "        self.wait(3)",
        '        FG = "#ffffff"\n'
        "        extra = {}\n        settings = {}\n"
        f"        axes = Axes(x_range=[0, 4, 1], y_range=[0, 4, 1], axis_config={config})\n"
        "        self.add(axes)\n        self.wait(3)",
    )
    assert "self.wait(3)" in CODE
    errors = check_code(payload(code))
    axis = [e for e in errors if "Axis configuration" in e or "numeric labels" in e]
    assert (not axis) is allowed, errors


def test_zip_labels_and_numeric_ranges_resolve_against_locked_facts() -> None:
    """2026-11-26 owner run (s5): zip(...) tick labels were unprovable, and "1-25 wt %"
    in the facts was read as 1 and -25, so a "25 wt %" label looked unsourced."""
    from menumotion_agent.adapters.code_policy import numbers

    assert numbers("concentrations (1-25 wt %)") == {"1", "25"}
    assert numbers("cooled to -25 C") == {"-25"}

    def scene(labels: str, facts: list[str]) -> CodeScene:
        code = CODE.replace(
            "        self.wait(3)",
            f"        for value, tick in zip([1, 25], {labels}):\n"
            "            self.add(Text(tick).shift(RIGHT * value))\n"
            "        self.wait(3)",
        )
        return payload(code).model_copy(update={"facts": facts})

    facts = ["Source", "Hydrogen peroxide (1-25 wt %) was prepared."]
    assert check_code(scene('["1", "25 wt %"]', facts)) == []
    assert check_code(scene('["1", "30 wt %"]', facts))  # Not in the facts.
    assert check_code(scene('["1", "25 wt %"]', ["Source", "Cooled to -25 wt %."]))


def test_label_loops_with_unresolved_columns_and_reused_names() -> None:
    """2026-11-27 owner run (s3, s6): labels from literal lists were refused because a
    sibling zip column held named colours, the zip sat inside enumerate, or the loop
    name was reused by a second label loop. Every displayed value still has to be a
    locked fact."""
    facts = ["Source", "Memristors and nanosensors are emerging device families."]

    def scene(first: str, second: str) -> CodeScene:
        code = CODE.replace(
            "        self.wait(3)",
            f"        for i, (x, nm) in enumerate(zip([0.0, 1.0], {first})):\n"
            "            self.add(Text(nm).shift(RIGHT * x))\n"
            f"        for nm, col in zip({second}, [RED, BLUE]):\n"
            "            self.add(Text(nm, color=col))\n"
            "        self.wait(3)",
        )
        return payload(code).model_copy(update={"facts": facts})

    assert check_code(scene('["Memristors", "nanosensors"]', '["device families"]')) == []
    assert check_code(scene('["Memristors", "quantum dots"]', '["device families"]'))
    assert check_code(scene('["Memristors", "nanosensors"]', '["new materials"]'))
