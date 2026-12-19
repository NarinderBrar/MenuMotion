"""Code-owned binding for the implemented feedback lab; never establishes review."""

from menumotion_specs.models import LabSpec, ReferenceCase

TEMPLATE = "feedback_delay_lab@1"
MODEL_VERSION = "information-horizon-gaussian@1"
OUTPUT_COLUMNS = frozenset(
    {
        "timeS",
        "feedbackMsdUm2",
        "yokedMsdUm2",
        "feedbackSurvival",
        "yokedSurvival",
    }
)


def reference_cases() -> list[ReferenceCase]:
    return [
        ReferenceCase(
            metric="freeMotionMsdAtMemoryTimeUm2",
            params={"memoryTimeS": 2.58, "speedUmPerS": 10, "translationalDiffusionUm2PerS": 0.29},
            expected=492.7,
            tolerance=0.05,
            source=(
                "Equation 3; docs/subsystems/Local_Reference_Cases.md; "
                "provisional tolerance awaiting domain reviewer"
            ),
        )
    ]


def bind_model(lab: LabSpec) -> LabSpec:
    """Called only after the existing reviewed-model gate passes at assembly."""
    return lab.model_copy(
        update={
            "evidence_label": "model_output",
            "chapters": [
                chapter.model_copy(update={"evidence_label": "model_output"})
                for chapter in lab.chapters
            ],
        }
    )
