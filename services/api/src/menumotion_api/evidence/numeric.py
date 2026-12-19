"""Pure numeric assertion extraction and conflict detection for evidence text."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from menumotion_specs.models import Issue

_MAX_TEXT = 20_000

_SYMBOL = r"[A-Za-z\u0391-\u03a9\u03b1-\u03c9]+(?:_[A-Za-z0-9]+)?"
_SIGN = r"[+\-\u2212]"
_NUMBER = rf"{_SIGN}?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?"
_ASSERTION = re.compile(
    rf"(?<!\w)(?P<symbol>{_SYMBOL})\s*=\s*(?P<value>{_NUMBER})"
    rf"(?:\s+(?P<unit>[^\s;,.)]+))?"
)


class NumericAssertion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str
    symbol: str
    value: float
    unit: str
    text: str


class DerivedValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str
    value: float
    unit: str
    relative_tolerance: float = 0.10
    source: str


def _normalize_symbol(symbol: str) -> str:
    return symbol.replace("\u03c4", "tau").replace("\u03b8", "theta")


def _format_quantity(value: float, unit: str) -> str:
    rendered = f"{value:g}"
    return f"{rendered} {unit}" if unit else rendered


def extract_assertions(evidence_id: str, text: str) -> list[NumericAssertion]:
    """Extract ``symbol = number unit`` assertions from manuscript text."""
    try:
        limited = text[:_MAX_TEXT]
        assertions: list[NumericAssertion] = []
        for match in _ASSERTION.finditer(limited):
            raw_value = match.group("value").replace("\u2212", "-")
            try:
                value = float(raw_value)
            except ValueError:
                continue
            assertions.append(
                NumericAssertion(
                    evidence_id=evidence_id,
                    symbol=_normalize_symbol(match.group("symbol")),
                    value=value,
                    unit=(match.group("unit") or "").strip(),
                    text=match.group(0),
                )
            )
        return assertions
    except Exception:
        return []


@dataclass
class _ConflictGroup:
    assertion: NumericAssertion
    reference: DerivedValue
    evidence_ids: list[str]
    seen_ids: set[str]


def find_conflicts(
    assertions: Sequence[NumericAssertion],
    derived: Sequence[DerivedValue],
) -> list[Issue]:
    """Report manuscript assertions that disagree with derived values."""
    groups: dict[tuple[str, float, str, float, str, str], _ConflictGroup] = {}
    for assertion in assertions:
        for reference in derived:
            if assertion.symbol != reference.symbol or assertion.unit != reference.unit:
                continue
            tolerance = reference.relative_tolerance * max(abs(reference.value), 1e-12)
            if abs(assertion.value - reference.value) <= tolerance:
                continue
            key = (
                assertion.symbol,
                assertion.value,
                assertion.unit,
                reference.value,
                reference.unit,
                reference.source,
            )
            if key not in groups:
                groups[key] = _ConflictGroup(
                    assertion=assertion,
                    reference=reference,
                    evidence_ids=[assertion.evidence_id],
                    seen_ids={assertion.evidence_id},
                )
            else:
                group = groups[key]
                if assertion.evidence_id not in group.seen_ids:
                    group.seen_ids.add(assertion.evidence_id)
                    group.evidence_ids.append(assertion.evidence_id)
            break

    issues: list[Issue] = []
    for group in groups.values():
        assertion = group.assertion
        reference = group.reference
        count = len(group.evidence_ids)
        suffix = f" (found in {count} claims)" if count > 1 else ""
        issues.append(
            Issue(
                code="numeric_conflict",
                severity="critical",
                message=(
                    f"Manuscript value {assertion.symbol} = "
                    f"{_format_quantity(assertion.value, assertion.unit)} conflicts "
                    f"with derived value {reference.symbol} = "
                    f"{_format_quantity(reference.value, reference.unit)} from "
                    f"{reference.source}. Approve stays blocked until the author "
                    f"resolves or acknowledges it.{suffix}"
                ),
                field_path=f"evidence/{group.evidence_ids[0]}",
                evidence_ids=group.evidence_ids,
            )
        )
    return issues
