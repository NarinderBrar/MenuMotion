"""Deterministic capability catalog export from the real planner catalog."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts.capability_pipeline.artifacts import ArtifactRecord, ArtifactStore
from scripts.capability_pipeline.contracts import CATALOG_SCHEMA


def export_catalog(artifacts: ArtifactStore) -> tuple[ArtifactRecord, dict[str, Any]]:
    """Export actual template capabilities and constraints, never a hand-written list."""
    try:
        from menumotion_api.planner.catalog import stub_catalog
    except Exception as exc:  # dependency failure is a blocked result, not a fake catalog
        payload: dict[str, Any] = {
            "schema": CATALOG_SCHEMA,
            "available": False,
            "error": f"{type(exc).__name__}: {exc}",
            "digest": "unavailable",
            "catalog_version": "unavailable",
            "templates": [],
        }
        return artifacts.write("catalog", payload), payload

    catalog = stub_catalog()
    templates: list[dict[str, Any]] = []
    for item in catalog.templates:
        schema = item.params_schema
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        templates.append(
            {
                "name": item.name,
                "adapter": str(item.adapter),
                "surface": item.surface,
                "status": item.status,
                "data": item.data,
                "chart": item.chart,
                "allowed_labels": list(item.allowed_labels),
                "required": sorted(str(key) for key in required),
                "properties": sorted(str(key) for key in properties),
                "additionalProperties": schema.get("additionalProperties"),
                "representative_frame": item.representative_frame,
            }
        )
    templates.sort(key=lambda entry: str(entry["name"]))
    payload = {
        "schema": CATALOG_SCHEMA,
        "available": True,
        "catalog_version": catalog.version,
        "digest": catalog.digest(),
        "templates": templates,
    }
    return artifacts.write("catalog", payload), payload


def catalog_index(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for entry in payload.get("templates", []):
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            result[str(entry["name"])] = entry
    return result


def template_constraints(
    index: dict[str, dict[str, Any]], name: str, required: list[str]
) -> tuple[bool, list[str]]:
    """Verify a claimed template against real schema constraints, not its name alone."""
    entry = index.get(name)
    if entry is None:
        return False, [f"template {name} is absent from the exported catalog"]
    problems: list[str] = []
    if entry.get("additionalProperties") is not False:
        problems.append(f"template {name} does not declare a closed parameter schema")
    available = set(entry.get("properties", []))
    missing = [item for item in required if item not in available]
    if missing:
        problems.append(f"template {name} lacks required rule parameters: {', '.join(missing)}")
    if entry.get("status") != "implemented":
        problems.append(f"template {name} has status {entry.get('status')!r}")
    return not problems, problems


def catalog_summary(payload: dict[str, Any]) -> dict[str, Any]:
    templates = payload.get("templates", [])
    return {
        "available": bool(payload.get("available")),
        "digest": payload.get("digest"),
        "version": payload.get("catalog_version"),
        "template_count": len(templates) if isinstance(templates, list) else 0,
    }


def load_rules(path: Path) -> dict[str, Any]:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise ValueError(f"Invalid capability rules file: {path}")
    return data
