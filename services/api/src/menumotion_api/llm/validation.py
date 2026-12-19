"""Bounded, source-free correction hints for structured model output."""

from typing import Any

from pydantic import ValidationError

MAX_ISSUES = 12
VALIDATOR_HINTS = {
    "Sketch keyframe times must increase": "Put keyframes in strictly increasing time order.",
    "Sketch keyframe value exceeds its property's limits": (
        "Use the permitted range for the animated property."
    ),
    "Sketch object IDs must be unique": "Give every object a unique ID.",
    "Sketch tracks require unique properties on existing objects": (
        "Target an existing object and use each object/property pair only once."
    ),
    "Sketch beats must advance in time": "Put explanatory beats in strictly increasing time order.",
    "A motion sketch needs a changing visual action": (
        "Include a track whose value changes over time."
    ),
}
HINTS = {
    "missing": "Provide this required field.",
    "string_type": "Use a string, not null or another type.",
    "string_too_short": "Provide a nonempty value of the required length.",
    "string_too_long": "Shorten this text to the schema limit.",
    "extra_forbidden": "Remove fields that are not in the schema.",
    "literal_error": "Choose one of the schema's allowed values.",
    "enum": "Choose one of the schema's allowed values.",
    "union_tag_invalid": "Choose an allowed object type from the schema.",
    "union_tag_not_found": "Provide the object type required by the schema.",
    "none_required": "Omit this field or use null for this object type.",
    "value_error": "Check cross-field constraints, references, ordering and motion.",
    "json_invalid": "Return one valid JSON object without markdown or duplicate keys.",
}


def schema_names(schema: dict[str, Any]) -> set[str]:
    """Only schema-owned path segments may appear in stored diagnostics."""
    names: set[str] = set()

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            names.update(value.get("properties", {}))
            for keyword in ("const", "enum"):
                tags = value.get(keyword, [])
                for tag in tags if isinstance(tags, list) else [tags]:
                    if isinstance(tag, str):
                        names.add(tag)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(schema)
    return names


def validation_issues(
    error: ValidationError | ValueError, schema: dict[str, Any]
) -> list[dict[str, str]]:
    if not isinstance(error, ValidationError):
        return [{"path": "/", "code": "json_invalid", "hint": HINTS["json_invalid"]}]
    names = schema_names(schema)
    issues = []
    for item in error.errors(include_input=False, include_url=False)[:MAX_ISSUES]:
        parts = [
            str(part)
            if isinstance(part, int) and 0 <= part <= 10000
            else part
            if isinstance(part, str) and part in names
            else "field"
            for part in item["loc"][:12]
        ]
        code = item["type"]
        hint = HINTS.get(code, "Match the field type and limits in the schema.")
        # Only exact, code-owned validator messages select a hint. Raw custom
        # exceptions and their context never leave this function.
        custom = str((item.get("ctx") or {}).get("error", ""))
        if custom in VALIDATOR_HINTS:
            hint = VALIDATOR_HINTS[custom]
        if (
            parts
            and parts[-1] == "figure_id"
            and code in {"missing", "string_type", "string_too_short"}
        ):
            hint = "Use a nonempty source figure ID from the evidence, or choose a primitive shape."
        issues.append(
            {
                "path": "/" + "/".join(parts),
                "code": code if code in HINTS else "schema_constraint",
                "hint": hint,
            }
        )
    return issues


def repair_prompt(original: str, issues: list[dict[str, str]], limit: int) -> str | None:
    from menumotion_api.llm.types import canonical

    prefix = (
        "\nVALIDATION_REPAIR_JSON\nRegenerate the complete response, correcting these fields. "
        "Use only evidence IDs from the original context; never invent a missing reference.\n"
    )
    for count in range(len(issues), 0, -1):
        candidate = original + prefix + canonical(issues[:count]).decode()
        if len(candidate.encode()) <= limit:
            return candidate
    return None
