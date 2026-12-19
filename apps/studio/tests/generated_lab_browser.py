"""Regression run of the generic generated-lab control check on a fixed fixture.

The check itself lives in scripts/check_generated_lab.py (also used by the planner's
verify_module). Run with ``make generated-lab-browser-check``; no model calls.
"""

import json
import sys
from pathlib import Path

from menumotion_agent.adapters.code_policy import code_hash
from menumotion_api.planner.lab_expression import evaluate, parse

from menumotion_specs.models import (
    GeneratedLabModule,
    Issue,
    LabControl,
    LabOutput,
    LabSpec,
    PageAnchor,
    ReferenceCase,
    SourceRef,
)

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.check_generated_lab import exercise  # noqa: E402

MODULE = ROOT / "apps/studio/tests/fixtures/generated-lab-module.js"
EXPRESSION = "a * exp(-k * t)"
SYMBOLS = frozenset({"a", "k", "t"})
REFERENCE_VALUES = (
    {"a": 2.0, "k": 0.5, "t": 1.0},
    {"a": 5.0, "k": 0.0, "t": 0.0},
    {"a": 0.0, "k": 2.0, "t": 3.0},
)


def fixture_lab() -> LabSpec:
    code = MODULE.read_text()
    node = parse(EXPRESSION, SYMBOLS)
    cases = [
        ReferenceCase(
            params=dict(values),
            metric="y",
            expected=evaluate(node, values),
            tolerance=1e-9,
            source="lab_expression v1",
        )
        for values in REFERENCE_VALUES
    ]
    anchor = PageAnchor(
        artifact_hash="sha256:" + "e" * 64,
        page=1,
        quote="y = a * exp(-k * t)",
    )
    return LabSpec.model_validate(
        {
            "mode": "generated_module",
            "template": "generated_lab@1",
            "model_version": "generated-lab-fixture-v1",
            "evidence_label": "model_output",
            "params": [
                {
                    "id": "a",
                    "label": "Amplitude",
                    "unit": "1",
                    "min": 0,
                    "max": 5,
                    "default": 2,
                    "source": "eq-decay",
                },
                {
                    "id": "k",
                    "label": "Rate",
                    "unit": "1/s",
                    "min": 0,
                    "max": 2,
                    "default": 0.5,
                    "source": "eq-decay",
                },
                {
                    "id": "t",
                    "label": "Time",
                    "unit": "s",
                    "min": 0,
                    "max": 10,
                    "default": 1,
                    "source": "eq-decay",
                },
            ],
            "seed": 7,
            "chapters": [
                {
                    "id": "chapter0",
                    "title": "Explore",
                    "viewer_goal": "Change the parameters and watch the decay.",
                    "preset": {"a": 2, "k": 0.5, "t": 1},
                    "visible_controls": ["a", "k", "t"],
                    "chart": None,
                    "takeaway": "The displayed value comes from the cited model.",
                    "evidence_label": "model_output",
                    "sources": [
                        SourceRef(evidence_id="eq-decay", anchor=anchor).model_dump(mode="json")
                    ],
                    "unresolved": [
                        Issue(
                            code="chart_not_applicable",
                            severity="info",
                            message="The 3D view replaces a data chart.",
                        ).model_dump(mode="json")
                    ],
                }
            ],
            "charts": [],
            "assumptions": [],
            "reference_cases": [case.model_dump(mode="json") for case in cases],
            "module": GeneratedLabModule(
                code=code,
                code_hash=code_hash(code),
                controls={
                    "a": LabControl(widget="slider", step=0.25),
                    "k": LabControl(widget="slider", step=0.1),
                    "t": LabControl(widget="select", options=[0.0, 1.0, 2.0, 3.0]),
                },
                outputs=[
                    LabOutput(
                        id="y",
                        label="Decay value",
                        unit="1",
                        expression=EXPRESSION,
                        equation_id="eq-decay",
                    )
                ],
                attempts=1,
            ).model_dump(mode="json"),
        }
    )


def main() -> None:
    report = exercise(fixture_lab())
    output = ROOT / ".cache/studio/generated-lab"
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, indent=2))
    if report["status"] == "skipped":
        print(f"SKIP: {report['reason']}")
        return
    if report["status"] != "passed":
        print(json.dumps(report, indent=2))
        raise SystemExit("FAIL: generated lab control check")
    print(
        f"PASS: {len(report['controls'])} controls, "
        f"{report['states_checked']} states checked against the evaluator"
    )


if __name__ == "__main__":
    main()
