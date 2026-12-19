"""Export the complete contract catalog deterministically."""

import argparse
import json
from pathlib import Path

from pydantic.json_schema import models_json_schema

from menumotion_specs.models import DOCUMENTS, SCHEMA_VERSION


def schema_text() -> str:
    references, schema = models_json_schema([(model, "validation") for model in DOCUMENTS])
    schema.update(
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": f"https://menumotion.local/schemas/{SCHEMA_VERSION}/catalog.json",
            "title": "SpecCatalog",
            "anyOf": [references[(model, "validation")] for model in DOCUMENTS],
        }
    )
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = Path("packages/spec-types/schema/catalog.json")
    expected = schema_text()
    if args.check:
        if not path.exists() or path.read_text() != expected:
            raise SystemExit("JSON Schema drift: run make contracts")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(expected)


if __name__ == "__main__":
    main()
