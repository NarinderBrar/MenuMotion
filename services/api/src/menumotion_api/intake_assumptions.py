"""Deterministic assumptions for real uploads; author corrections take precedence."""

import re
from pathlib import PurePosixPath
from typing import Any

RECORDED_TOKENS = {
    "paper",
    "points",
    "measured",
    "measurement",
    "measurements",
    "recorded",
    "experiment",
    "experimental",
    "observed",
    "raw",
}
MODEL_TOKENS = {
    "interpolated",
    "interpolation",
    "model",
    "simulated",
    "simulation",
    "fit",
    "fitted",
    "predicted",
    "prediction",
    "theory",
    "theoretical",
}


def dataset_label(path: str) -> str | None:
    tokens = set(re.split(r"[_\-.\s]+", PurePosixPath(path).stem.casefold()))
    recorded = bool(tokens & RECORDED_TOKENS)
    model = bool(tokens & MODEL_TOKENS)
    if recorded == model:
        return None
    return "recorded_data" if recorded else "model_output"


def count_units(report: dict[str, Any], corrected: dict[str, str]) -> dict[str, str]:
    conflicts = {
        problem.get("column")
        for problem in report.get("issues", [])
        if problem["code"] == "unit_conflict"
    }
    units = {}
    for problem in report.get("issues", []):
        column = problem.get("column")
        if (
            problem["code"] != "missing_unit"
            or not isinstance(column, str)
            or column in corrected
            or column in conflicts
            or report.get("columns", {}).get(column, {}).get("type") != "DOUBLE"
        ):
            continue
        name = column.casefold()
        if (
            name.endswith("_count")
            or name.startswith(("n_", "num_", "number_of_"))
            or name in {"count", "n"}
        ):
            units[column] = "count"
    return units


def normalized(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def manuscript_candidate(items: list[dict[str, Any]], instructions: str) -> tuple[str, str] | None:
    pdfs = [item for item in items if item["report"].get("kind") == "pdf"]
    if len(pdfs) == 1:
        return str(pdfs[0]["source_id"]), "the only PDF in the upload"
    # Match a substantial filename in the instructions or an explicitly named paper
    # title in first-page text. Do not guess from incidental shared words.
    titles = re.findall(
        r"^\s*(?:#{1,6}\s*)?(?:paper(?:\s+title)?|manuscript\s+title|title)\s*:\s*(.+)$",
        instructions,
        re.I | re.M,
    )
    instruction_words = f" {normalized(instructions)} "
    matches = []
    for item in pdfs:
        name = normalized(PurePosixPath(item["path"]).stem)
        first_page = normalized(
            " ".join(
                chunk["text"]
                for chunk in item["report"].get("chunks", [])
                if chunk.get("anchor", {}).get("page") == 1
            )
        )
        if (len(name.split()) >= 3 and f" {name} " in instruction_words) or any(
            normalized(title)
            and (
                f" {normalized(title)} " in f" {name} "
                or f" {normalized(title)} " in f" {first_page} "
            )
            for title in titles
        ):
            matches.append(str(item["source_id"]))
    if len(matches) == 1:
        return matches[0], "matches the paper title in the instructions"
    return None
