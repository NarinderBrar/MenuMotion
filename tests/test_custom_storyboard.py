"""Detailed shots use custom code, with fake providers and synthetic evidence only."""

from copy import deepcopy
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_agent.adapters.code_policy import check_code
from menumotion_api.change_requests import prepare_items
from menumotion_api.planner.assemble import build_storyboard
from menumotion_api.planner.catalog import stub_catalog
from menumotion_api.planner.contracts import (
    InstructionReport,
    PlanProposal,
    ProposedPage,
    ProposedSection,
)
from menumotion_api.planner.custom_plan import (
    PROMPT,
    CustomShot,
    CustomStoryboard,
    scoped_storyboard,
)
from menumotion_api.planner.renderers import renderer_mix
from menumotion_api.planner.rules import validate_plan
from menumotion_api.planner.service import combined_proposal
from menumotion_api.production import current_item_issues, draft_item_issues
from menumotion_api.production_mode import detailed_storyboard
from pydantic import ValidationError
from test_generated_video import (
    BLENDER_CODE,
    FakeGateway,
    document,
    figure_doc,
    frames,
    payload,
    store,
)
from test_planner_rules import pack

from menumotion_specs.models import SceneDirection


def direction(**changes: Any) -> SceneDirection:
    return SceneDirection(
        renderer="manim",
        renderer_reason="A spatial apparatus comparison.",
        three_d_fit=3,
        visual_intent="Compare the bottle and clamps.",
        objects=["bottle", "clamps"],
        motion="Reveal the compared conditions.",
        camera="Orbit gently, then hold.",
    ).model_copy(update=changes)


@pytest.mark.parametrize("count", [1, 5])
def test_author_treatment_survives_direction_assembly_and_generation(count: int) -> None:
    scenes = [shot(i).proposed() for i in range(1, count + 1)]
    chosen = renderer_mix(scenes, requested="blender_cycles")
    assert all(s.renderer == "blender_cycles" for s in chosen)
    assert all(s.direction and s.direction.renderer == "blender_cycles" for s in chosen)
    validated = validate_plan(
        PlanProposal(
            scenes=chosen,
            lab=None,
            page=ProposedPage(
                title="Source", sections=[ProposedSection(kind="video", title="Source")]
            ),
        ),
        pack=pack(),
        catalog=stub_catalog(),
        instructions=InstructionReport(target_seconds=120, lab_requested=False),
    )
    board = build_storyboard(validated, pack(), stub_catalog(), narration_source="script")
    assert all(s.direction and s.direction.renderer == "blender_cycles" for s in board.scenes)
    assert all(
        s.generation
        and s.generation.adapter == "blender_code"
        and s.generation.render_style == "realistic"
        for s in board.scenes
    )


def shot(index: int = 1, **changes: Any) -> CustomShot:
    return CustomShot(
        id=f"s{index}",
        title="Source",
        narration="Source",
        duration_s=15,
        evidence_ids=["claim"],
        direction=direction(),
    ).model_copy(update=changes)


def test_detailed_plans_once_without_catalog_or_sketch_and_routes_spatial_shots() -> None:
    class Gateway:
        def __init__(self) -> None:
            self.calls: list[Any] = []

        def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            self.calls.append((args, kwargs))
            result = (
                {
                    "topics": [
                        {
                            "id": "t1",
                            "title": "Source",
                            "kind": "method",
                            "claim_ids": ["claim"],
                            "dataset_ids": [],
                        }
                    ]
                }
                if len(self.calls) == 1
                else CustomStoryboard(scenes=[shot(i) for i in range(1, 5)]).model_dump(mode="json")
            )
            return {"id": str(uuid4()), "status": "succeeded", "result": result}

    gateway = Gateway()
    proposal, _, _ = combined_proposal(
        gateway,  # type: ignore[arg-type]
        uuid4(),
        uuid4(),
        "synthetic-detailed",
        stub_catalog(),
        {
            "outputs": {"video": True, "lab": False, "page": False},
            "evidence": {"claims": [{"id": "claim"}]},
        },
        8192,
        detailed=True,
    )
    assert len(gateway.calls) == 2  # topic selection plus one storyboard call
    args, kwargs = gateway.calls[-1]
    assert args[4] == PROMPT and issubclass(args[6], CustomStoryboard) and kwargs["locked"]
    assert "TEMPLATE_CATALOG" not in args[4].system
    schema = CustomStoryboard.model_json_schema()
    properties = schema["$defs"]["CustomShot"]["properties"]
    assert not {"template", "params", "sketch", "nearest_alternative"}.intersection(properties)
    proposal = proposal.model_copy(update={"scenes": renderer_mix(proposal.scenes)})
    assert {s.renderer for s in proposal.scenes} == {"manim", "blender_workbench", "blender_cycles"}
    validated = validate_plan(
        proposal,
        pack=pack(),
        catalog=stub_catalog(),
        instructions=InstructionReport(target_seconds=60, lab_requested=False),
    )
    assert not validated.blocking
    board = build_storyboard(validated, pack(), stub_catalog(), narration_source="script")
    assert board.production_style == "detailed"
    assert all(s.visual is None and s.direction is not None for s in board.scenes)
    assert {s.generation.adapter for s in board.scenes if s.generation} == {
        "manim_code",
        "blender_code",
    }


def test_template_based_renderer_reasons_are_rejected_before_caching() -> None:
    value = shot().model_dump()
    value["direction"]["renderer_reason"] = "No matching Blender template is available."
    with pytest.raises(ValidationError, match="shot content"):
        CustomShot.model_validate(value)


def test_custom_output_rejects_unknown_sources_and_duplicate_ids_before_caching() -> None:
    output = scoped_storyboard({"evidence": {"claims": [{"id": "claim"}]}})
    output.model_validate({"scenes": [shot().model_dump(mode="json")]})
    for scenes in ([shot(evidence_ids=["unknown"])], [shot(), shot()]):
        with pytest.raises(ValidationError):
            output.model_validate({"scenes": [s.model_dump(mode="json") for s in scenes]})


def test_kept_original_images_cannot_be_silently_redrawn_with_an_animated_figure() -> None:
    output = scoped_storyboard(
        {
            "evidence": {"figures": [{"id": "original"}, {"id": "animated"}]},
            "instructions": {"figure_treatments": {"original": "original", "animated": "animate"}},
        }
    )
    with pytest.raises(ValidationError, match="separate shots"):
        output.model_validate(
            {"scenes": [shot(evidence_ids=["original", "animated"]).model_dump(mode="json")]}
        )


@pytest.mark.parametrize(
    "body",
    [
        'names = ["Source", "Source"]\nfor p in range(2):\n    self.add(Text(names[p]))',
        'for x, name, term in [(0, "Source", "Source"), (1, "Source", "Source")]:\n'
        "    self.add(Text(name), Text(term))",
        'for p, name in enumerate(["Source", "Source"]):\n    self.add(Text(name))',
        'name = "Source"\nself.add(Text(name))',
        'for name in ["fixation", "mask", "Source"]:\n'
        '    if name == "fixation":\n        self.wait(1)\n'
        '    elif name == "mask":\n        self.wait(1)\n'
        "    else:\n        self.add(Text(name))",
        "for load in range(2):\n    self.add(Circle(radius=0.2 + load * 0.1))",
    ],
)
def test_literal_backed_labels_and_harmless_local_names(body: str) -> None:
    source = "from manim import *\nclass GeneratedScene(Scene):\n    def construct(self):\n"
    source += "\n".join("        " + line for line in body.splitlines())
    assert not check_code(payload(source))


@pytest.mark.parametrize(
    "body",
    [
        'names = ["Source", "999"]\nfor p in range(2):\n    self.add(Text(names[p]))',
        'names = ["Source"]\nnames[0] = "999"\nself.add(Text(names[0]))',
        'names = [["Source"]]\nnames[0].append("999")\nself.add(Text(names[0][1]))',
        'names = ["Source"]\nalias = names\nalias[0] = "999"\nself.add(Text(names[0]))',
        'for row in [["Source"]]:\n    row.append("999")\n    self.add(Text(row[0]))',
        'for row in [["Source"]]:\n    row[0] = "999"\n'
        "    for name in row:\n        self.add(Text(name))",
        'name = "Source"\nname = "999"\nself.add(Text(name))',
        'name = "Source"\nself.add(Text(name + "999"))',
        'for name in ["Source", "999"]:\n'
        '    if name == "Source":\n        self.wait(1)\n'
        "    else:\n        self.add(Text(name))",
        'load = "Source"\nload("file")',
        'self.add(np.load("file"))',
        'names = ["\\\\input{secrets}"]\nself.add(MathTex(names[0]))',
    ],
)
def test_mutated_unknown_or_unsafe_label_sources_stay_rejected(body: str) -> None:
    source = "from manim import *\nclass GeneratedScene(Scene):\n    def construct(self):\n"
    source += "\n".join("        " + line for line in body.splitlines())
    assert check_code(payload(source))


def test_failed_scene_regeneration_can_switch_to_blender_without_changing_siblings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from menumotion_api.planner import generated_video as module

    doc = document()
    doc["storyboard"]["production_style"] = "detailed"
    before = deepcopy(doc)
    gateway = FakeGateway([BLENDER_CODE])
    original_generate = module.generate_video
    monkeypatch.setattr(
        module,
        "generate_video",
        lambda *a, **kw: original_generate(*a, **kw, render=lambda *_: frames()),
    )
    after = module.regenerate_scene(
        doc,
        doc["storyboard"]["scenes"][0]["id"],
        "3D animation with Blender",
        store=store(),
        project=uuid4(),
        owner=uuid4(),
        gateway=gateway,  # type: ignore[arg-type]
        key="synthetic-style",
    )
    assert after["visual"]["adapter"] == "blender_code"
    assert after["generation"]["route"] == "generated"
    assert after["direction"]["renderer"] == "blender_workbench"
    code_call = next(call for call in gateway.calls if call["output"] is module.CodeOutput)
    assert "fallback" not in code_call["context"]
    assert code_call["context"]["author_presentation_request"] == "3D animation with Blender"
    assert code_call["context"]["production_direction"]["renderer"] == "blender_workbench"
    assert doc == before


def test_existing_detailed_style_requests_bypass_template_editor() -> None:
    doc = document()
    doc["storyboard"]["production_style"] = "detailed"
    before = doc["storyboard"]["scenes"][0]
    calls = []

    def regenerate(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(args)
        return deepcopy(before)

    class NoTemplateCalls:
        def run(self, *args: Any, **kwargs: Any) -> None:
            raise AssertionError("Detailed style changes must not enter the template editor")

    result = prepare_items(
        doc,
        [
            {
                "target": {"surface": "video", "item": before["id"]},
                "text": "3D animation with Blender",
            }
        ],
        pack(),
        [],
        NoTemplateCalls(),  # type: ignore[arg-type]
        uuid4(),
        uuid4(),
        "synthetic-style",
        regenerate=regenerate,
    )
    assert result[0]["error"] is None and calls[0][1] == "3D animation with Blender"


def test_source_image_treatment_mismatch_is_advisory_but_excluded_sources_still_block() -> None:
    doc = figure_doc()
    s = doc["storyboard"]["scenes"][0]
    s["visual"] = {
        "adapter": "manim",
        "template": "figure_callout@1",
        "params": {"figure_id": "figure-1", "motion": "none"},
    }
    doc["storyboard"]["figure_workflow"] = {"choices": {"figure-1": "animate"}}
    issues = current_item_issues(doc)
    findings = [
        i for group in issues.values() for i in group if i["code"] == "figure_recreation_required"
    ]
    assert findings and all(i["severity"] == "warning" for i in findings)
    assert not draft_item_issues({"document": doc})
    doc["storyboard"]["figure_workflow"]["choices"]["figure-1"] = "exclude"
    assert draft_item_issues({"document": doc})


def test_custom_plan_preserves_evidence_checks() -> None:
    candidate = shot(duration_s=60, evidence_ids=["missing"]).proposed()
    plan = PlanProposal(
        scenes=[candidate],
        lab=None,
        page=ProposedPage(title="Source", sections=[ProposedSection(kind="video", title="Source")]),
    )
    validated = validate_plan(
        plan,
        pack=pack(),
        catalog=stub_catalog(),
        instructions=InstructionReport(target_seconds=60, lab_requested=False),
    )
    assert validated.blocking and {i.code for i in validated.issues} >= {
        "unknown_evidence",
        "unsourced_scene",
    }
    assert not detailed_storyboard({"storyboard": {"production_style": "basic", "scenes": []}})


def test_literal_label_support_does_not_bypass_status_tag_rule() -> None:
    from menumotion_api.planner.generated_video import check_generated_code

    code = (
        "from manim import *\nclass GeneratedScene(Scene):\n    def construct(self):\n"
        '        tag = "AI voice"\n        self.add(Text(tag))\n'
    )
    candidate = payload(code).model_copy(update={"facts": ["AI voice"]})
    assert not check_code(candidate)
    assert any("status tag" in issue for issue in check_generated_code(candidate))


def test_original_figures_keep_a_renderable_whole_source_shot() -> None:
    candidate = shot(duration_s=60, evidence_ids=["figure"]).proposed()
    plan = PlanProposal(
        scenes=[candidate],
        lab=None,
        page=ProposedPage(
            title="Source",
            sections=[ProposedSection(kind="video", title="Source")],
        ),
    )
    validated = validate_plan(
        plan,
        pack=pack(),
        catalog=stub_catalog(),
        instructions=InstructionReport(
            target_seconds=60,
            lab_requested=False,
            figure_treatments={"figure": "original"},
        ),
    )
    board = build_storyboard(
        validated,
        pack(),
        stub_catalog(),
        narration_source="script",
        figure_treatments={"figure": "original"},
    )
    assert board.scenes[0].visual is not None
    assert board.scenes[0].visual.params == {"figure_id": "figure", "motion": "none"}
    assert not any(i.code == "scene_not_generated" for i in board.scenes[0].unresolved)


def test_preview_thumbnail_uses_the_same_selected_candidate_as_video() -> None:
    from menumotion_api.planner.generated_video import ReviewRender, generate_video
    from menumotion_api.previews import listing
    from menumotion_api.revision_rules import checked_document, sealed_document

    project = uuid4()
    doc = generate_video(
        document(),
        store=store(),
        project=project,
        owner=uuid4(),
        gateway=FakeGateway(),  # type: ignore[arg-type]
        key="synthetic-preview",
        detailed=True,
        treatments={},
        render=lambda *_: ReviewRender(frames(), b"synthetic-video"),
    )
    checked = checked_document(sealed_document(doc, 1, None))
    scene = checked.storyboard.scenes[0]
    conn = MagicMock()

    def query(sql: str, params: Any) -> MagicMock:
        result = MagicMock()
        if "FROM scene_previews" in sql:
            result.fetchall.return_value = [
                {
                    "scene_id": scene.id,
                    "content_hash": scene.content_hash,
                    "artifact_id": "old-frame",
                    "status": "rendered",
                }
            ]
        elif "mime='video/mp4'" in sql:
            result.fetchone.return_value = {"id": "selected-video"}
        elif "mime='image/png'" in sql:
            result.fetchone.return_value = {"id": "selected-frame"}
        return result

    conn.execute.side_effect = query
    value = listing(conn, project, checked)
    preview = value["previews"][0]
    assert preview["artifact_url"].endswith("/scene-review/selected-frame")
    assert preview["video_url"].endswith("/scene-review/selected-video")
    assert preview["artifact_id"] == "selected-frame"
    assert value["timeline"]["clips"][0]["artifact_url"] == preview["artifact_url"]
