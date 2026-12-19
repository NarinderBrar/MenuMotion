"""Validate parser-produced crops, preserve PDF provenance, and expose frozen figure sources."""

import base64
import hashlib
import io
import json
import math
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from menumotion_pipeline.queue import JobConflict
from psycopg.types.json import Jsonb

from menumotion_api.projects import ProjectStore


def save_figures(
    conn: Any, store: ProjectStore, pid: UUID, source: dict[str, Any], report: dict[str, Any]
) -> dict[str, Any]:
    from PIL import Image

    figures = report.get("figures", [])
    if not isinstance(figures, list) or len(figures) > 24:
        raise JobConflict("PDF figure limit exceeded")
    prepared, total = [], 0
    for figure in figures:
        try:
            raw = base64.b64decode(figure["png_base64"], validate=True)
            total += len(raw)
            page = figure["page"]
            if (
                type(page) is not int
                or not 1 <= page <= report["pages"]
                or not 0 < len(raw) <= 512 * 1024
                or total > 3 * 1024 * 1024
                or figure["sha256"] != "sha256:" + hashlib.sha256(raw).hexdigest()
                or not isinstance(figure["caption"], str)
                or not 8 <= len(figure["caption"]) <= 8192
            ):
                raise ValueError("Figure identity or limit differs")
            with Image.open(io.BytesIO(raw)) as image:
                if (
                    image.format != "PNG"
                    or (image.width, image.height) != (figure["width"], figure["height"])
                    or not 1 <= image.width <= 1600
                    or not 1 <= image.height <= 1600
                ):
                    raise ValueError("Figure shape differs")
                image.verify()
            bbox = figure["bbox"]
            if not isinstance(bbox, dict) or len(json.dumps(bbox)) > 2048:
                raise ValueError("Figure provenance is invalid")
            for key in ("l", "t", "r", "b"):
                if type(bbox[key]) not in (int, float) or not math.isfinite(bbox[key]):
                    raise ValueError("Figure coordinates are invalid")
            prepared.append((figure, raw))
        except (ValueError, KeyError, TypeError, OSError) as error:
            raise JobConflict("Invalid extracted PDF figure") from error
    stored = []
    for figure, raw in prepared:
        row = conn.execute(
            "SELECT id,mime,classification FROM artifacts WHERE project_id=%s AND sha256=%s",
            (pid, figure["sha256"]),
        ).fetchone()
        if row and (row["mime"] != "image/png" or row["classification"] != "private"):
            raise JobConflict("Existing figure has incompatible provenance")
        identifier = row["id"] if row else uuid4()
        if not row:
            key = f"projects/{pid}/objects/{figure['sha256'][7:]}"
            store.store.put_object(
                store.settings.s3_bucket, key, io.BytesIO(raw), len(raw), content_type="image/png"
            )
            conn.execute(
                "INSERT INTO artifacts(id,project_id,sha256,object_key,mime,size_bytes,kind,"
                "classification,producer,tool_versions) "
                "VALUES (%s,%s,%s,%s,'image/png',%s,'derived','private','parser-pdf-figure-v1',%s)",
                (
                    identifier,
                    pid,
                    figure["sha256"],
                    key,
                    len(raw),
                    Jsonb(
                        {
                            "source_sha256": source["sha256"],
                            "page": str(figure["page"]),
                            "bbox": json.dumps(figure["bbox"]),
                        }
                    ),
                ),
            )
        conn.execute(
            "INSERT INTO artifact_parents VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            (pid, identifier, UUID(source["artifact_id"])),
        )
        stored.append(
            {
                **{key: value for key, value in figure.items() if key != "png_base64"},
                "artifact_id": str(identifier),
                "source_sha256": source["sha256"],
            }
        )
    return {**report, "figures": stored} if figures else report


def profile_ids(sources: list[dict[str, Any]]) -> list[str]:
    """Parser profiles that bind the sources. Figures extracted from a PDF have no
    profile of their own; their manuscript's profile already covers them."""
    return sorted(source["profile_id"] for source in sources if "profile_id" in source)


def figure_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = list(sources)
    for source in sources:
        if source.get("role") != "manuscript":
            continue
        for index, figure in enumerate(source["report"].get("figures", [])):
            if figure.get("source_sha256") != source["sha256"] or not figure.get("artifact_id"):
                raise JobConflict("Extracted figure provenance differs from the frozen manuscript")
            result.append(
                {
                    "source_id": str(uuid5(NAMESPACE_URL, source["source_id"] + figure["sha256"])),
                    "path": f"pdf-figure-{index + 1}.png",
                    "sha256": figure["sha256"],
                    "role": "figure",
                    "evidence_label": "illustration",
                    "mime": "image/png",
                    "artifact_id": figure["artifact_id"],
                    "report": {"kind": "image"},
                }
            )
    return result


def figure_artifact(conn: Any, pid: UUID, sha: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT a.id,a.sha256,a.size_bytes,a.object_key,"
        "CASE WHEN a.mime='application/octet-stream' "
        "THEN (SELECT s.metadata->>'mime' FROM source_items s WHERE s.project_id=a.project_id "
        "AND s.artifact_id=a.id LIMIT 1) ELSE a.mime END AS mime FROM artifacts a "
        "WHERE a.project_id=%s AND a.sha256=%s AND a.classification='private'",
        (pid, sha),
    ).fetchone()
    return (
        dict(row)
        if row
        and row["mime"] in {"image/png", "image/jpeg"}
        and 0 < row["size_bytes"] <= 2 * 1024 * 1024
        else None
    )
