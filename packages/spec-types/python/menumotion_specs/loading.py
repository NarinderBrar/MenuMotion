"""Read persisted, versioned documents without silently upgrading their meaning."""

import json
from typing import NoReturn

from menumotion_specs.canonical import validate_json
from menumotion_specs.models import SCHEMA_VERSION, Document, JsonValue


def unique_object(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value: str) -> NoReturn:
    raise ValueError(f"Non-JSON numeric constant: {value}")


def load_document[T: Document](model: type[T], text: str) -> T:
    payload = json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)
    validate_json(payload)
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"An explicit supported schema_version ({SCHEMA_VERSION}) is required")
    return model.model_validate(payload)
