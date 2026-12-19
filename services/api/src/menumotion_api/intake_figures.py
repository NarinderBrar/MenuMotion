"""Stable identities and author video treatments for parser-extracted manuscript figures."""

import re
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from menumotion_specs.models import FigureTreatment as FigureTreatment


def extracted_figures(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    figures: dict[str, dict[str, Any]] = {}
    for item in items:
        if item.get("report", {}).get("kind") != "pdf":
            continue
        for index, figure in enumerate(item["report"].get("figures", [])):
            if figure.get("source_sha256") != item["sha256"] or not figure.get("artifact_id"):
                continue
            identity = "fig-" + uuid5(NAMESPACE_URL, str(item["source_id"]) + figure["sha256"]).hex
            if identity in figures:
                figures[identity]["pages"] = sorted(
                    set([*figures[identity]["pages"], figure["page"]])
                )
                continue
            caption = figure["caption"]
            label = re.match(r"\s*((?:Figure|Fig\.?|Table)\s*\d+[a-z]?)\b", caption, re.I)
            figures[identity] = {
                "id": identity,
                "source_id": str(item["source_id"]),
                "source_sha256": item["sha256"],
                "sha256": figure["sha256"],
                "artifact_id": figure["artifact_id"],
                "path": item["path"],
                "label": label[1] if label else f"Figure {index + 1}",
                "caption": caption,
                "page": figure["page"],
                "pages": [figure["page"]],
            }
    return list(figures.values())
