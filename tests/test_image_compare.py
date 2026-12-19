"""Pair source integrity, treatment compatibility and synchronized camera states."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from menumotion_agent.adapters.image_compare import (
    Comparison,
    decode,
    pixel_box,
    provenance,
    trace,
    validate_plan,
    verify_provenance,
    viewport,
)
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_api.planner.contracts import InstructionReport
from PIL import Image
from test_manim_adapter import manim_spec
from test_planner_rules import pack, proposal, scene, validate

from menumotion_specs.models import FigureEvidence, FigureTreatment, Timing

NARRATION = "Compare the highlighted regions. Then return to both complete source images."


def params() -> dict[str, Any]:
    return dict(json.loads(Path("adapters/manim/examples/image_compare.json").read_text()))


def png(mode: str = "RGB", colour: Any = "#56b4e9") -> bytes:
    output = io.BytesIO()
    Image.new(mode, (40, 24), colour).save(output, format="PNG")
    return output.getvalue()


def sources() -> Any:
    evidence = pack()
    first = next(item for item in evidence.items if isinstance(item, FigureEvidence))
    evidence.items.extend(
        [
            first.model_copy(update={"id": "figure-a"}, deep=True),
            first.model_copy(update={"id": "figure-b"}, deep=True),
        ]
    )
    return evidence


def test_static_and_zoom_have_whole_source_endings_and_shared_relative_views() -> None:
    spec = manim_spec("image_compare@1", "preview")
    plan = Comparison.model_validate(spec.params)
    assert validate_plan(spec, NARRATION) == []
    assert viewport(plan, 0) == viewport(plan, 1) == (0.0, 0.0, 1.0, 1.0)
    assert viewport(plan, 0.5) == tuple(plan.focus.region) if plan.focus else False
    sizes = {"figure": (400, 240), "comparison": (240, 400)}
    mid = trace(spec, sizes, 15)
    assert mid["crops"]["figure"] == [20, 12, 220, 132]
    assert mid["crops"]["comparison"] == [12, 20, 132, 220]
    assert pixel_box((1, 1), (0.75, 0.75, 0.25, 0.25)) == (0, 0, 1, 1)
    assert validate_plan(spec, "Changed narration")
    assert ManimAdapter().validate(spec.model_copy(update={"timing": Timing(fps=15, frames=5)}))
    indices = [0, 1, 2]
    versions = provenance(spec, sizes, indices)
    assert verify_provenance(spec, versions, indices)
    broken = {**versions, "comparison_views": "{}"}
    assert not verify_provenance(spec, broken, indices)
    assert not verify_provenance(
        spec, {**versions, "comparison_sizes": '["figure","comparison"]'}, indices
    )
    static = spec.model_copy(update={"params": {**spec.params, "focus": None}})
    assert all(trace(static, sizes, i)["view"] == [0.0, 0.0, 1.0, 1.0] for i in range(30))


@pytest.mark.parametrize("defect", ["bounds", "aspect", "zoom", "timing", "ids", "labels", "code"])
def test_invalid_contracts_are_refused(defect: str) -> None:
    value = params()
    if defect == "bounds":
        value["focus"]["region"] = [0.8, 0.8, 0.5, 0.5]
    elif defect == "aspect":
        value["focus"]["region"] = [0, 0, 0.5, 0.3]
    elif defect == "zoom":
        value["focus"]["region"] = [0, 0, 0.1, 0.1]
    elif defect == "timing":
        value["focus"]["return_start"] = 0.1
    elif defect == "ids":
        value["comparison_id"] = value["figure_id"]
    elif defect == "labels":
        value["right_label"] = value["left_label"]
    else:
        value["code"] = "arbitrary renderer code"
    with pytest.raises(ValueError):
        Comparison.model_validate(value)
    assert ManimAdapter().validate(
        manim_spec("image_compare@1").model_copy(update={"params": value})
    )


def test_image_pixels_are_preserved_and_unsupported_encodings_rejected() -> None:
    values = {"figure": png(), "comparison": png("RGB", "#e69f00")}
    decoded = decode(values)
    assert decoded["figure"].getpixel((4, 4)) == (86, 180, 233)
    assert decoded["comparison"].getpixel((4, 4)) == (230, 159, 0)
    for bad in (png("RGBA", (20, 30, 40, 120)), png("I;16", 1024), b"not png"):
        with pytest.raises(ValueError):
            decode({**values, "comparison": bad})


@pytest.mark.parametrize(
    "focus,treatment,blocking",
    [
        (True, "animate_original", False),
        (False, "original", False),
        (True, "original", True),
        (False, "animate_original", True),
        (True, "animate", True),
        (False, "exclude", True),
    ],
)
def test_both_figure_choices_are_enforced(
    focus: bool, treatment: FigureTreatment, blocking: bool
) -> None:
    value = params()
    if not focus:
        value["focus"] = None
    checked = validate(
        proposal(
            scenes=[
                scene(
                    template="image_compare@1",
                    params=value,
                    narration=NARRATION,
                    evidence_ids=["figure-a", "figure-b"],
                )
            ]
        ),
        evidence=sources(),
        report=InstructionReport(
            target_seconds=90.0, figure_treatments={"figure-a": treatment, "figure-b": treatment}
        ),
    )
    assert checked.blocking == blocking


def test_secondary_exclusion_missing_citation_and_mixed_labels_block_approval() -> None:
    value = params()
    cases: list[tuple[list[str], dict[str, FigureTreatment]]] = [
        (["figure-a"], {}),
        (["figure-a", "figure-b"], {"figure-b": "exclude"}),
    ]
    for ids, treatments in cases:
        checked = validate(
            proposal(
                scenes=[
                    scene(
                        template="image_compare@1",
                        params=value,
                        narration=NARRATION,
                        evidence_ids=ids,
                    )
                ]
            ),
            evidence=sources(),
            report=InstructionReport(target_seconds=90.0, figure_treatments=treatments),
        )
        assert checked.blocking
    evidence = sources()
    evidence.items[-1] = evidence.items[-1].model_copy(update={"evidence_label": "recorded_data"})
    checked = validate(
        proposal(
            scenes=[
                scene(
                    template="image_compare@1",
                    params=value,
                    narration=NARRATION,
                    evidence_ids=["figure-a", "figure-b"],
                )
            ]
        ),
        evidence=evidence,
    )
    assert any(i.code == "comparison_evidence_labels" for i in checked.issues)


def test_figure_proposals_bind_both_comparison_sources() -> None:
    from uuid import uuid4

    from menumotion_api.figure_workflow import initial_workflow
    from scripts.check_local_revisions import fixture_document

    document = fixture_document(uuid4())
    figures = [
        item
        for item in sources().items
        if isinstance(item, FigureEvidence) and item.id in {"figure-a", "figure-b"}
    ]
    document["evidence"]["items"].extend(item.model_dump(mode="json") for item in figures)
    shot = document["storyboard"]["scenes"][0]
    shot["visual"] = {"adapter": "manim", "template": "image_compare@1", "params": params()}
    shot["sources"] = [
        {"evidence_id": item.id, "anchor": item.source.model_dump(mode="json")} for item in figures
    ]
    shot["narration"]["text"] = NARRATION
    result = initial_workflow(document, {item.id: "animate_original" for item in figures}, [])
    proposals = result["storyboard"]["figure_workflow"]["proposals"]
    assert {item["figure_id"] for item in proposals} == {"figure-a", "figure-b"}
    assert all(
        item["readiness"] == "ready_for_review" and item["fidelity"] == "source_preserving"
        for item in proposals
    )
    assert all(item["production"][0]["template"] == "image_compare@1" for item in proposals)
