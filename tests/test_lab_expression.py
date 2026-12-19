from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

import pytest
from menumotion_api.planner.lab_expression import ExpressionError, evaluate, free_symbols, parse

FIXTURE = (
    Path(__file__).resolve().parents[1] / "packages/lab-runtime/tests/fixtures/expressions.json"
)
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_text())


@pytest.mark.parametrize("case", CASES)
def test_shared_fixture_case(case: dict[str, Any]) -> None:
    source: str = case["expr"]
    symbols: dict[str, float] = case["symbols"]
    if "error" in case:
        with pytest.raises(ExpressionError) as error:
            evaluate(parse(source, frozenset(symbols)), symbols)
        assert str(error.value) == case["error"]
        return
    value = evaluate(parse(source, frozenset(symbols)), symbols)
    assert math.isclose(value, case["expected"], rel_tol=1e-12, abs_tol=1e-12)


def test_free_symbols_ignore_constants_and_functions() -> None:
    node = parse("a * exp(-k * t) + pi", frozenset({"a", "k", "t"}))
    assert free_symbols(node) == frozenset({"a", "k", "t"})


def random_expression(rng: random.Random, depth: int = 0) -> str:
    leaves = ["0", "1", "2", "x", "y", "pi", "e", "1e-1"]
    if depth >= 3 or rng.random() < 0.3:
        return rng.choice(leaves)
    choice = rng.choice(["unary", "binary", "call"])
    if choice == "unary":
        return f"(-{random_expression(rng, depth + 1)})"
    if choice == "binary":
        op = rng.choice(["+", "-", "*", "/", "^"])
        return f"({random_expression(rng, depth + 1)} {op} {random_expression(rng, depth + 1)})"
    functions = [("sqrt", 1), ("abs", 1), ("exp", 1), ("min", 2), ("max", 2), ("pow", 2)]
    name, arity = rng.choice(functions)
    args = ", ".join(random_expression(rng, depth + 1) for _ in range(arity))
    return f"{name}({args})"


def test_seeded_random_expressions_only_raise_expression_error() -> None:
    rng = random.Random(20261119)
    for _ in range(200):
        source = random_expression(rng)
        values = {"x": rng.uniform(0.1, 2), "y": rng.uniform(0.1, 2)}
        try:
            value = evaluate(parse(source, frozenset({"x", "y"})), values)
        except ExpressionError:
            continue
        assert isinstance(value, float)
