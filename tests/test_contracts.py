import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from menumotion_specs.canonical import canonical_json, content_hash, seal, verify_content_hash
from menumotion_specs.loading import load_document
from menumotion_specs.models import DOCUMENTS, JobEnvelope, ProjectSpec

FIXTURES = Path("packages/spec-types/fixtures")


def project_payload() -> dict[str, Any]:
    payload: dict[str, Any] = json.loads((FIXTURES / "project-v1.json").read_text())
    return payload


def generated_payload() -> dict[str, Any]:
    payload = project_payload()
    payload["lab"].update(
        mode="generated_module",
        model_version="generated-lab@1.0.0",
        reference_cases=[
            {
                "params": {"fuel": 5.0},
                "metric": "v",
                "expected": 10.0,
                "tolerance": 0.0,
                "source": "lab_expression v1",
            }
        ],
        module={
            "code": "export default function createLab(api) {}",
            "code_hash": "sha256:" + "a" * 64,
            "controls": {"fuel": {"widget": "slider"}},
            "outputs": [
                {
                    "id": "v",
                    "label": "Speed",
                    "unit": "um/s",
                    "expression": "fuel * 2",
                    "equation_id": "e01",
                }
            ],
            "attempts": 1,
        },
    )
    return payload


def test_project_roundtrip_and_nested_hashes() -> None:
    project = ProjectSpec.model_validate_json((FIXTURES / "project-v1.json").read_text())
    assert ProjectSpec.model_validate_json(project.model_dump_json()) == project
    assert verify_content_hash(project)
    assert verify_content_hash(project.storyboard)
    assert verify_content_hash(project.storyboard.scenes[0])
    assert project.lab is not None and verify_content_hash(project.lab.chapters[0])


def test_threejs_job_envelope_roundtrip() -> None:
    job = JobEnvelope.model_validate_json((FIXTURES / "job-v1.json").read_text())
    assert job.adapter == "threejs"
    assert job.timing.frames == 600
    assert JobEnvelope.model_validate_json(job.model_dump_json()) == job


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("schema_version",), "2.0.0", "literal_error"),
        (("injected_code",), "print('hello')", "extra_forbidden"),
        (("brief", "findings", 0, "evidence_ids"), ["missing"], "known claim"),
        (("storyboard", "scenes", 0, "sources", 0, "anchor", "quote"), "Changed", "anchor"),
        (("storyboard", "scenes", 0, "narration", "start"), 21, "after start"),
        (("storyboard", "scenes", 0, "visual", "template"), "line_reveal", "string_pattern"),
        (("lab", "params", 0, "default"), 6, "bounds"),
        (("lab", "params", 0, "source"), None, "marked assumed"),
        (("lab", "chapters", 0, "preset", "fuel"), 6, "out of bounds"),
        (("lab", "chapters", 0, "visible_controls"), ["missing"], "unknown control"),
        (("lab", "charts", 0, "x"), "unknown_column", "unknown dataset column"),
        (("lab", "constants"), {"bad": float("nan")}, "finite_number"),
        (("evidence", "items", 1, "units"), {}, "explicit unit"),
        (("page", "sections", 0, "evidence_ids"), ["missing"], "unknown evidence"),
        (("storyboard", "scenes", 0, "visual"), None, "unresolved issue"),
    ],
)
def test_invalid_project_is_rejected(
    path: tuple[str | int, ...], value: object, message: str
) -> None:
    payload = project_payload()
    target = payload
    for key in path[:-1]:
        target = target[key]  # type: ignore[index]
    target[path[-1]] = value  # type: ignore[index]
    with pytest.raises(ValidationError, match=message):
        ProjectSpec.model_validate(payload)


def test_duplicate_scene_ids_and_overlapping_timing_are_rejected() -> None:
    payload = project_payload()
    scene = copy.deepcopy(payload["storyboard"]["scenes"][0])
    payload["storyboard"]["scenes"].append(scene)
    with pytest.raises(ValidationError, match="Duplicate scene"):
        ProjectSpec.model_validate(payload)
    scene["id"] = "s02"
    with pytest.raises(ValidationError, match="cannot overlap"):
        ProjectSpec.model_validate(payload)


def test_private_artifact_cannot_be_selected_as_public_file() -> None:
    payload = project_payload()
    payload["page"]["public_files"] = [
        {"name": "manuscript", "sha256": "sha256:" + "a" * 64, "visibility": "private"}
    ]
    with pytest.raises(ValidationError, match="public"):
        ProjectSpec.model_validate(payload)


def test_simulation_requires_model_reference_cases_and_honest_label() -> None:
    payload = project_payload()
    payload["lab"]["mode"] = "reviewed_simulation"
    with pytest.raises(ValidationError, match="model version and reference cases"):
        ProjectSpec.model_validate(payload)
    payload["lab"].update(
        model_version="reviewed-core@1.0.0",
        reference_cases=[
            {"params": {"fuel": 5}, "metric": "v", "expected": 10, "tolerance": 0, "source": "c01"}
        ],
        evidence_label="recorded_data",
    )
    with pytest.raises(ValidationError, match="model_output"):
        ProjectSpec.model_validate(payload)


def test_generated_module_lab_is_valid() -> None:
    project = ProjectSpec.model_validate(generated_payload())
    assert project.lab is not None and project.lab.module is not None
    assert project.lab.module.outputs[0].expression == "fuel * 2"
    assert ProjectSpec.model_validate_json(project.model_dump_json()) == project


def test_generated_module_lab_requires_a_module() -> None:
    payload = generated_payload()
    payload["lab"].pop("module")
    with pytest.raises(ValidationError, match="requires a module"):
        ProjectSpec.model_validate(payload)


def test_module_is_rejected_on_other_lab_modes() -> None:
    payload = generated_payload()
    payload["lab"].update(mode="data_explorer", model_version=None, reference_cases=[])
    with pytest.raises(ValidationError, match="generated_module mode"):
        ProjectSpec.model_validate(payload)


def test_generated_module_controls_must_use_parameter_ids() -> None:
    payload = generated_payload()
    payload["lab"]["module"]["controls"] = {"missing": {"widget": "slider"}}
    with pytest.raises(ValidationError, match="unknown control"):
        ProjectSpec.model_validate(payload)


def test_generated_module_toggle_requires_binary_bounds() -> None:
    payload = generated_payload()
    payload["lab"]["module"]["controls"]["fuel"]["widget"] = "toggle"
    with pytest.raises(ValidationError, match="Toggle requires 0/1 bounds"):
        ProjectSpec.model_validate(payload)


def test_edit_invalidates_own_hash_and_resealing_keeps_nested_hashes() -> None:
    project = ProjectSpec.model_validate(project_payload())
    old_storyboard_hash = project.storyboard.content_hash
    project.page.title = "Changed title"
    assert not verify_content_hash(project.page)
    assert not verify_content_hash(project)
    project.page = seal(project.page)
    updated = seal(project)
    assert verify_content_hash(updated)
    assert updated.storyboard.content_hash == old_storyboard_hash


@pytest.mark.parametrize("vector", json.loads((FIXTURES / "hash-vectors.json").read_text()))
def test_shared_canonical_hash_vectors(vector: dict[str, Any]) -> None:
    assert canonical_json(vector["input"]).decode() == vector["canonical"]
    assert content_hash(vector["input"]) == vector["sha256"]


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 2**53, 10**1000, "\ud800", {1: "x"}])
def test_canonical_json_rejects_nonportable_values(value: Any) -> None:
    with pytest.raises(ValueError):
        canonical_json(value)


def test_schema_exports_every_planned_contract() -> None:
    schema = json.loads(Path("packages/spec-types/schema/catalog.json").read_text())
    assert {model.__name__ for model in DOCUMENTS} <= schema["$defs"].keys()
    assert schema["$defs"]["SceneSpec"]["additionalProperties"] is False
    assert schema["$defs"]["ProjectSpec"]["properties"]["schema_version"]["const"] == "1.0.0"
    assert schema["$defs"]["JsonValue"]["anyOf"]


def test_persisted_document_loader_requires_explicit_version() -> None:
    text = (FIXTURES / "project-v1.json").read_text()
    assert verify_content_hash(load_document(ProjectSpec, text))
    payload = json.loads(text)
    for version in [None, "0.9.0", "2.0.0"]:
        if version is None:
            payload.pop("schema_version", None)
        else:
            payload["schema_version"] = version
        with pytest.raises(ValueError, match="schema_version"):
            load_document(ProjectSpec, json.dumps(payload))


@pytest.mark.parametrize(
    "text",
    [
        '{"schema_version":"1.0.0","schema_version":"2.0.0"}',
        '{"schema_version":"1.0.0","nested":{"x":1,"x":2}}',
        '{"schema_version":"1.0.0","value":NaN}',
    ],
)
def test_persisted_document_loader_rejects_ambiguous_json(text: str) -> None:
    with pytest.raises(ValueError):
        load_document(ProjectSpec, text)


def test_template_planner_cannot_propose_generated_module() -> None:
    from menumotion_api.planner.contracts import ProposedLab

    with pytest.raises(ValidationError):
        ProposedLab(
            mode="generated_module",  # type: ignore[arg-type]
            template="generated_lab@1",
            evidence_label="model_output",
        )
