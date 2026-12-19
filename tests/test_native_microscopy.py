"""Native microscopy source binding, guided-view contract and treatment intent."""

import hashlib
import io
import json
import struct
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from menumotion_agent.adapters.manim_adapter import ManimAdapter
from menumotion_agent.adapters.native_microscopy import (
    TEMPLATE,
    MicroscopyBinding,
    binding_params,
    decode,
    image_mode,
    provenance,
    trace,
    validate_plan,
    verify_provenance,
)
from menumotion_agent.adapters.scientific_image_inputs import DisplayWindow, preview, sha256
from menumotion_api.planner.contracts import InstructionReport
from PIL import Image, TiffImagePlugin
from test_manim_adapter import manim_spec
from test_planner_rules import pack, proposal, scene, validate

from menumotion_specs.models import ArtifactRef, FigureEvidence, FigureTreatment

NARRATION = (
    "Start with the raw source; now examine the Double Em mCherry cells field at L1; "
    "return to the whole source."
)


def tiff() -> bytes:
    image = Image.frombytes("I;16", (3, 2), struct.pack("<6H", 0, 100, 200, 300, 400, 65535))
    output = io.BytesIO()
    tags = TiffImagePlugin.ImageFileDirectory_v2()
    image.save(output, format="TIFF", tiffinfo=tags)
    return output.getvalue()


def params(raw: bytes | None = None) -> dict[str, Any]:
    if raw is None:
        raw = tiff()
    _, report = preview(raw, sha256(raw), DisplayWindow(low=100, high=400))
    benchmark = json.loads(Path("docs/benchmarks/Phase_D_Microscopy_Input_v1.json").read_text())
    return binding_params(
        figure_id="figure-microscopy",
        report=report,
        paper_sha256=sha256(b"paper"),
        repository_file_id=11885912,
        repository_md5=hashlib.md5(raw, usedforsecurity=False).hexdigest(),
        dataset_doi=benchmark["dataset_doi"],
        dataset_version=benchmark["dataset_version"],
        source_label=benchmark["source_label"],
        focus=benchmark["guided_focus"],
        source_artifact_id=str(uuid4()),
    )


def spec_with(raw: bytes | None = None, value: dict[str, Any] | None = None) -> Any:
    if raw is None:
        raw = tiff()
    value = params(raw) if value is None else value
    spec = manim_spec(TEMPLATE, "preview")
    return spec.model_copy(
        update={
            "params": value,
            "inputs": [ArtifactRef(name="source", sha256=value["source_sha256"])],
        }
    )


def test_source_bytes_and_guided_view_are_source_preserving() -> None:
    raw = tiff()
    spec = spec_with(raw)
    assert validate_plan(spec, NARRATION) == []
    assert validate_plan(spec, "Unrelated narration.")
    decoded = decode(spec, {"source": raw})
    assert set(decoded) == {"source"}
    assert decoded["source"].size == (3, 2)
    assert decoded["source"].getpixel((0, 0)) == (0, 0, 0)
    assert decoded["source"].getpixel((2, 1)) == (255, 255, 255)
    assert trace(spec, (3, 2), 0)["view"] == [0.0, 0.0, 1.0, 1.0]
    assert trace(spec, (3, 2), spec.timing.frames - 1)["view"] == [0.0, 0.0, 1.0, 1.0]
    assert trace(spec, (3, 2), spec.timing.frames - 1)["ending_state"] == (
        "whole_source_with_context"
    )
    assert trace(spec, (3, 2), 10)["view"] != [0.0, 0.0, 1.0, 1.0]
    versions = provenance(spec, (3, 2), [0, 1, 2])
    assert verify_provenance(spec, versions, [0, 1, 2])
    assert not verify_provenance(spec, {**versions, "microscopy_views": "{}"}, [0, 1, 2])
    with pytest.raises(ValueError, match="repository checksum"):
        decode(spec, {"source": raw + b"\x00"})
    assert image_mode(TEMPLATE, spec.params, "figure-microscopy") == "guided"
    assert image_mode(TEMPLATE, spec.params, "other-figure") is None


@pytest.mark.parametrize(
    "defect",
    ["unbound", "input", "region", "timing", "label", "narration", "hash"],
)
def test_invalid_contracts_are_refused(defect: str) -> None:
    value = params()
    if defect == "unbound":
        value["source_artifact_id"] = "unbound"
    elif defect == "region":
        value["focus"]["region"] = [0.8, 0.8, 0.5, 0.5]
    elif defect == "timing":
        value["focus"]["return_start"] = 0.1
    elif defect == "label":
        value["source_label"] = "A very long source label that cannot fit the reviewed frame"
    elif defect == "narration":
        value["focus"]["narration_anchor"] = "not in the narration"
    elif defect == "hash":
        value["source_sha256"] = "sha256:" + "0" * 64
    spec = spec_with(value=value)
    if defect == "input":
        spec = spec.model_copy(
            update={"inputs": [ArtifactRef(name="source", sha256=sha256(b"other"))]}
        )
    elif defect == "hash":
        spec = spec.model_copy(
            update={"inputs": [ArtifactRef(name="source", sha256=params()["source_sha256"])]}
        )
    if defect in {"region", "timing"}:
        with pytest.raises(ValueError):
            MicroscopyBinding.model_validate(value)
        return
    assert ManimAdapter().validate(spec) or validate_plan(spec, NARRATION)


@pytest.mark.parametrize(
    "treatment,blocking",
    [
        ("animate_original", False),
        ("original", True),
        ("animate", True),
        ("exclude", True),
    ],
)
def test_figure_treatments_are_preserved(treatment: FigureTreatment, blocking: bool) -> None:
    value = params()
    evidence = pack(recorded=True)
    figure = next(item for item in evidence.items if isinstance(item, FigureEvidence))
    source = figure.model_copy(
        update={
            "id": "figure-microscopy",
            "artifact": figure.artifact.model_copy(update={"sha256": value["source_sha256"]}),
        }
    )
    evidence.items.append(source)
    checked = validate(
        proposal(
            scenes=[
                scene(
                    template=TEMPLATE,
                    params=value,
                    narration=NARRATION,
                    evidence_ids=["figure-microscopy"],
                    evidence_label="recorded_data",
                )
            ]
        ),
        evidence=evidence,
        report=InstructionReport(
            target_seconds=90.0, figure_treatments={"figure-microscopy": treatment}
        ),
    )
    assert checked.blocking == blocking
