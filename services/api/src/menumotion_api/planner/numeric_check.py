"""Bounded, deterministic numeric checks; rows stay in this process."""

from collections.abc import Callable
from itertools import islice

from menumotion_api.evidence.derived import saturating_values
from menumotion_api.evidence.numeric import extract_assertions, find_conflicts
from menumotion_specs.models import ClaimEvidence, DatasetEvidence, EvidencePack, Issue

MAX_DATASETS = 8
MAX_COLUMN_PAIRS = 16
# Small local provider registry. Every provider implements the saturating pair contract.
PROVIDERS = (saturating_values,)


def normalize_unit(unit: str) -> str:
    return "".join(unit.split()).replace("µ", "μ")


def numeric_issues(
    pack: EvidencePack, rows_for: Callable[[str], list[dict[str, str]]]
) -> list[Issue]:
    assertions = [
        assertion.model_copy(update={"unit": normalize_unit(assertion.unit)})
        for item in pack.items
        if isinstance(item, ClaimEvidence)
        for assertion in extract_assertions(item.id, item.statement)
    ]
    v_units = {a.unit for a in assertions if a.symbol == "v_max"}
    k_units = {a.unit for a in assertions if a.symbol == "K"}
    if not v_units or not k_units:
        return []
    values = []
    datasets_checked = 0
    for item in pack.items:
        if not isinstance(item, DatasetEvidence):
            continue
        pairs = list(
            islice(
                (
                    (x, y)
                    for x in item.source.columns
                    if normalize_unit(item.units[x]) in k_units
                    for y in item.source.columns
                    if x != y and normalize_unit(item.units[y]) in v_units
                ),
                MAX_COLUMN_PAIRS,
            )
        )
        if not pairs:
            continue
        if datasets_checked >= MAX_DATASETS:
            break
        datasets_checked += 1
        rows = rows_for(item.id)
        for x, y in pairs:
            for provider in PROVIDERS:
                try:
                    values.extend(
                        provider(
                            rows,
                            x,
                            y,
                            unit_v_max=normalize_unit(item.units[y]),
                            unit_k=normalize_unit(item.units[x]),
                            source=f"dataset {item.id} ({x}, {y})",
                        )
                    )
                except (ValueError, OverflowError):
                    # Non-numeric columns or an unfittable series provide no reference.
                    continue
    return find_conflicts(assertions, values)
