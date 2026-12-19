import shutil
import subprocess
from collections.abc import Iterator
from copy import deepcopy
from typing import Any
from uuid import uuid4

import pytest
from menumotion_api.planner.generated_lab import (
    CodeOutput,
    LabModelOutput,
    generate_lab,
)
from menumotion_api.planner.lab_expression import evaluate, parse
from test_planner_assemble import pack as template_pack
from test_planner_assemble import validated

from menumotion_specs.models import (
    ClaimEvidence,
    EquationEvidence,
    EvidencePack,
    PageAnchor,
)

HASH = "sha256:" + "c" * 64
VALID_CODE = """export default function createLab(api) {
  const geometry = new api.THREE.BoxGeometry(1, 1, 1);
  const material = new api.THREE.MeshStandardMaterial({ color: 0x25 });
  const mesh = new api.THREE.Mesh(geometry, material);
  api.root.appendChild(mesh);
  return {
    controls() {
      return [{ id: "k", kind: "parameter", label: "Rate" }];
    },
    update(values) {
      const output = api.evaluate(values).v;
      mesh.scale.set(1, output, 1);
    },
    outputs() { return { v: mesh.scale.y }; },
    dispose() { geometry.dispose(); material.dispose(); },
  };
}
"""
BAD_CODE = """export default function createLab(api) {
  return {
    controls() { return []; },
    update(values) { fetch("/untrusted"); },
    outputs() { return {}; },
    dispose() {},
  };
}
"""


def evidence() -> EvidencePack:
    equation = EquationEvidence(
        id="gen-eq",
        expression="v = k * t",
        source=PageAnchor(artifact_hash=HASH, page=1, quote="v = k * t"),
    )
    claim = ClaimEvidence(
        id="gen-claim",
        statement="k is 2 per second.",
        evidence_label="model_output",
        source=PageAnchor(artifact_hash=HASH, page=1, quote="k = 2 s^-1"),
    )
    return EvidencePack(items=[*template_pack().items, equation, claim])


def model() -> LabModelOutput:
    return LabModelOutput.model_validate(
        {
            "params": [
                {
                    "id": "t",
                    "label": "t",
                    "unit": "s",
                    "min": 0,
                    "max": 10,
                    "default": 1,
                    "source": None,
                    "assumed": True,
                },
                {
                    "id": "k",
                    "label": "k",
                    "unit": "1/s",
                    "min": 0,
                    "max": 5,
                    "default": 2,
                    "source": "gen-claim",
                },
            ],
            "constants": {},
            "controls": {"k": {"widget": "slider", "step": 0.1}},
            "outputs": [
                {
                    "id": "v",
                    "label": "Speed",
                    "unit": "um/s",
                    "expression": "k * t",
                    "equation_id": "gen-eq",
                }
            ],
            "assumptions": ["t is held fixed because its source is not cited."],
        }
    )


def invented_model() -> LabModelOutput:
    value = model().model_dump(mode="json")
    value["params"].append(
        {
            "id": "z",
            "label": "z",
            "unit": "1",
            "min": 0,
            "max": 1,
            "default": 0.5,
            "source": "gen-claim",
        }
    )
    value["outputs"][0]["expression"] = "k * z"
    return LabModelOutput.model_validate(value)


def assumed_control_model() -> LabModelOutput:
    value = model().model_dump(mode="json")
    value["controls"]["t"] = {"widget": "slider", "step": 0.1}
    return LabModelOutput.model_validate(value)


class FakeGateway:
    def __init__(self, models: list[LabModelOutput], codes: list[str]) -> None:
        self.models = models
        self.codes = codes
        self.calls: list[dict[str, Any]] = []
        self.model_calls = 0
        self.code_calls = 0

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        context, output = args[5], args[6]
        self.calls.append({"prompt": args[4], "context": deepcopy(context), "output": output})
        if output is LabModelOutput:
            result = self.models[min(self.model_calls, len(self.models) - 1)].model_dump(
                mode="json"
            )
            self.model_calls += 1
        else:
            assert output is CodeOutput
            result = {"code": self.codes[min(self.code_calls, len(self.codes) - 1)]}
            self.code_calls += 1
        return {"id": str(uuid4()), "status": "succeeded", "result": result}


def document() -> dict[str, Any]:
    return {
        "brief": {"problem": "Synthetic generated lab."},
        "intake_report": {"instructions": {"audience": "general readers"}},
        "storyboard": {"style_guide": None},
    }


def run(
    gateway: FakeGateway,
    pack: EvidencePack | None = None,
    verify_module: Any = None,
) -> tuple[Any, Any]:
    return generate_lab(
        document(),
        validated=validated(),
        pack=pack or evidence(),
        gateway=gateway,  # type: ignore[arg-type]
        project=uuid4(),
        owner=uuid4(),
        key="test",
        seed=42,
        verify_module=verify_module,
    )


def test_happy_path_builds_a_valid_lab_and_reference_cases() -> None:
    lab, record = run(FakeGateway([model()], [VALID_CODE]))
    assert record.route == "generated" and record.attempts == 1
    assert lab is not None and lab.mode == "generated_module"
    assert lab.template == "generated_lab@1"
    assert lab.model_version is not None and lab.model_version.startswith("generated-lab-v1+")
    assert lab.chapters[0].visible_controls == ["k"]
    assert lab.chapters[0].unresolved[0].code == "chart_not_applicable"
    assert lab.module is not None and lab.module.code_hash.startswith("sha256:")
    assert lab.reference_cases
    params = {item.id: item.default for item in lab.params}
    node = parse(lab.module.outputs[0].expression, frozenset(params))
    expected = evaluate(node, params)
    assert lab.reference_cases[0].expected == pytest.approx(expected)


def test_no_equations_returns_none_without_gateway_calls() -> None:
    gateway = FakeGateway([model()], [VALID_CODE])
    lab, record = run(gateway, template_pack())
    assert lab is None and record.route == "fallback" and record.attempts == 0
    assert gateway.calls == []


def test_invented_symbol_is_repaired_on_the_second_attempt() -> None:
    gateway = FakeGateway([invented_model(), model()], [VALID_CODE])
    lab, record = run(gateway)
    assert lab is not None and record.route == "generated"
    assert record.attempts == 2 and gateway.model_calls == 2
    assert "absent from its cited equation" in record.history[0].issues[0]


def test_assumed_parameter_cannot_be_offered_as_a_control() -> None:
    gateway = FakeGateway([assumed_control_model(), model()], [VALID_CODE])
    lab, record = run(gateway)
    assert lab is not None and record.route == "generated"
    assert record.attempts == 2
    assert "Assumed parameter t" in record.history[0].issues[0]


def test_policy_failure_repairs_then_falls_back_after_four_attempts() -> None:
    gateway = FakeGateway([model()], [BAD_CODE])
    lab, record = run(gateway)
    assert lab is not None and lab.mode == "data_explorer"
    assert record.route == "fallback" and record.attempts == 4
    assert record.reason and gateway.code_calls == 4
    # The accepted model is kept: code repairs don't pay for a new model.
    assert gateway.model_calls == 1
    code_contexts = [c["context"] for c in gateway.calls if c["output"] is CodeOutput]
    assert code_contexts[0]["previous_errors"] == []
    assert code_contexts[1]["previous_errors"]


def test_missing_node_falls_back_with_a_clear_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("node")

    monkeypatch.setattr(subprocess, "run", missing)
    gateway = FakeGateway([model()], [VALID_CODE])
    lab, record = run(gateway)
    assert lab is not None and record.route == "fallback"
    assert "Node is unavailable" in record.reason
    # A setup failure stops at once instead of retrying paid calls.
    assert record.attempts == 1 and gateway.code_calls == 1


def test_node_absent_from_path_falls_back_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import shutil

    monkeypatch.setattr(shutil, "which", lambda name: None)
    gateway = FakeGateway([model()], [VALID_CODE])
    lab, record = run(gateway)
    assert record.route == "fallback" and record.attempts == 0
    assert gateway.calls == []


def test_policy_script_path_does_not_depend_on_working_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from menumotion_api.planner.generated_lab import POLICY_SCRIPT

    assert POLICY_SCRIPT.is_absolute() and POLICY_SCRIPT.is_file()
    monkeypatch.chdir(tmp_path)
    lab, record = run(FakeGateway([model()], [VALID_CODE]))
    assert record.route == "generated"


def test_skipped_control_check_becomes_a_visible_note() -> None:
    def skipped(lab: Any) -> tuple[list[str], list[str]]:
        return [], ["Headless control check skipped: Chrome or Chromium is not installed"]

    lab, record = run(FakeGateway([model()], [VALID_CODE]), verify_module=skipped)
    assert record.route == "generated"
    assert lab.module.qa_notes[-1].startswith("Headless control check skipped")


def test_failed_control_check_repairs_only_the_code() -> None:
    results: Iterator[tuple[list[str], list[str]]] = iter(
        [(["Control k has no element with accessible label 'Rate'"], []), ([], [])]
    )
    gateway = FakeGateway([model()], [VALID_CODE])
    lab, record = run(gateway, verify_module=lambda lab: next(results))
    assert record.route == "generated" and record.attempts == 2
    assert gateway.model_calls == 1 and gateway.code_calls == 2
    code_contexts = [c["context"] for c in gateway.calls if c["output"] is CodeOutput]
    assert "accessible label" in code_contexts[1]["previous_errors"][0]


def document_with_evidence(pack: EvidencePack) -> dict[str, Any]:
    from menumotion_specs.canonical import seal

    return {
        "evidence": seal(EvidencePack(items=[], unresolved=[])).model_dump(mode="json"),
        "lab": None,
    }


def test_install_generated_lab_embeds_cited_evidence_and_record() -> None:
    from menumotion_api.planner.generated_lab import install_lab

    pack = evidence()
    lab, record = run(FakeGateway([model()], [VALID_CODE]), pack)
    result = install_lab(document_with_evidence(pack), lab, record, pack)
    from menumotion_specs.models import LabSpec

    installed = LabSpec.model_validate(result["lab"])
    assert installed.generation is not None and installed.generation.route == "generated"
    embedded = {item["id"] for item in result["evidence"]["items"]}
    assert installed.module is not None
    assert {output.equation_id for output in installed.module.outputs} <= embedded
    assert {p.source for p in installed.params if p.source} <= embedded
    assert result["evidence"]["content_hash"].startswith("sha256:")


def test_install_fallback_keeps_template_lab_and_records_why() -> None:
    from menumotion_api.planner.generated_lab import install_lab

    lab, record = run(FakeGateway([model()], [BAD_CODE]))
    template = lab.model_dump(mode="json")
    result = install_lab({"evidence": {}, "lab": template}, None, record, evidence())
    assert result["lab"]["mode"] == template["mode"]
    assert result["lab"]["generation"]["route"] == "fallback"


@pytest.mark.parametrize(
    ("report", "failures", "note"),
    [
        ({"status": "passed"}, [], None),
        ({"status": "failed", "errors": ["Lab canvas is blank"]}, ["Lab canvas is blank"], None),
        ({"status": "skipped", "reason": "Playwright is not installed"}, [], "Playwright"),
    ],
)
def test_run_control_check_reads_the_report(
    monkeypatch: pytest.MonkeyPatch, report: dict[str, Any], failures: list[str], note: Any
) -> None:
    import json
    from pathlib import Path

    import menumotion_api.planner.generated_lab as module

    def fake_run(command: list[str], **kwargs: Any) -> Any:
        assert "PYTHONPATH" not in kwargs["env"] and kwargs["cwd"] == module.REPO
        Path(command[command.index("--report") + 1]).write_text(json.dumps(report))
        return subprocess.CompletedProcess(command, 0)

    lab, _ = run(FakeGateway([model()], [VALID_CODE]))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/uv")
    monkeypatch.setattr(subprocess, "run", fake_run)
    got_failures, notes = module.run_control_check(lab)
    assert got_failures == failures
    assert (note is None and notes == []) or (note is not None and note in notes[0])


def test_run_control_check_timeout_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    import menumotion_api.planner.generated_lab as module

    def slow(command: list[str], **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    lab, _ = run(FakeGateway([model()], [VALID_CODE]))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/uv")
    monkeypatch.setattr(subprocess, "run", slow)
    failures, notes = module.run_control_check(lab)
    assert failures and "timed out" in failures[0] and notes == []


def test_lab_progress_names_each_step() -> None:
    messages: list[str] = []
    generate_lab(
        document(),
        validated=validated(),
        pack=evidence(),
        gateway=FakeGateway([invented_model(), model()], [VALID_CODE]),  # type: ignore[arg-type]
        project=uuid4(),
        owner=uuid4(),
        key="progress",
        seed=42,
        verify_module=lambda lab: ([], []),
        progress=messages.append,
    )
    assert (
        messages[0] == "Interactive lab: building the model from 1 cited equation (attempt 1 of 4)"
    )
    assert any("attempt 1 of 4 failed: " in m and m.endswith("trying again") for m in messages)
    assert (
        "Interactive lab: testing every control in a headless browser (attempt 2 of 4)" in messages
    )
    assert messages[-1] == "Interactive lab: accepted on attempt 2"
