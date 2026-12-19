from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, cast

MAX_SOURCE_LENGTH = 2000
MAX_NODES = 256
MAX_DEPTH = 64

FUNCTION_ARITY = {
    "sqrt": 1,
    "exp": 1,
    "log": 1,
    "log10": 1,
    "sin": 1,
    "cos": 1,
    "tan": 1,
    "abs": 1,
    "min": 2,
    "max": 2,
    "pow": 2,
}
CONSTANTS = {"pi": math.pi, "e": math.e}


class ExpressionError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Number:
    value: float


@dataclass(frozen=True, slots=True)
class Symbol:
    name: str


@dataclass(frozen=True, slots=True)
class Unary:
    operand: Node


@dataclass(frozen=True, slots=True)
class Binary:
    op: Literal["+", "-", "*", "/", "^"]
    left: Node
    right: Node


@dataclass(frozen=True, slots=True)
class Call:
    name: str
    args: tuple[Node, ...]


Node = Number | Symbol | Unary | Binary | Call

_TokenKind = Literal[
    "number", "ident", "plus", "minus", "star", "slash", "caret", "lparen", "rparen", "comma"
]
# ASCII only (digits and space/tab/CR/LF), so the TypeScript evaluator matches exactly.
_SPACE = re.compile(r"[ \t\r\n]*")
_TOKEN = re.compile(
    r"[ \t\r\n]*(?:(?P<number>[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]{0,63})"
    r"|(?P<plus>\+)|(?P<minus>-)|(?P<star>\*)|(?P<slash>/)|(?P<caret>\^)"
    r"|(?P<lparen>\()|(?P<rparen>\))|(?P<comma>,))"
)


@dataclass(frozen=True, slots=True)
class _Token:
    kind: _TokenKind
    text: str


def _tokenize(source: str) -> tuple[_Token, ...]:
    tokens: list[_Token] = []
    position = 0
    while position < len(source):
        if _SPACE.fullmatch(source, position):
            break
        match = _TOKEN.match(source, position)
        if not match:
            raise ExpressionError("Invalid expression")
        kind = match.lastgroup
        if kind is None:
            raise ExpressionError("Invalid expression")
        tokens.append(_Token(cast(_TokenKind, kind), match.group(kind)))
        position = match.end()
    return tuple(tokens)


class _Parser:
    def __init__(self, tokens: tuple[_Token, ...], symbols: frozenset[str]) -> None:
        self._tokens = tokens
        self._symbols = symbols
        self._position = 0
        self._nesting = 0

    def _enter(self) -> None:
        # Brackets, call arguments, unary minus and exponents each nest one level.
        # Checked while parsing so deep input can't exhaust the recursion limit.
        self._nesting += 1
        if self._nesting > MAX_DEPTH:
            raise ExpressionError("Expression too large")

    def parse(self) -> Node:
        if not self._tokens:
            raise ExpressionError("Invalid expression")
        node = self._expression()
        if self._position != len(self._tokens):
            raise ExpressionError("Invalid expression")
        return node

    def _peek(self) -> _Token | None:
        if self._position >= len(self._tokens):
            return None
        return self._tokens[self._position]

    def _accept(self, kind: _TokenKind) -> bool:
        token = self._peek()
        if token is not None and token.kind == kind:
            self._position += 1
            return True
        return False

    def _expect(self, kind: _TokenKind) -> None:
        if not self._accept(kind):
            raise ExpressionError("Invalid expression")

    def _expression(self) -> Node:
        node = self._term()
        token = self._peek()
        while token is not None and token.kind in {"plus", "minus"}:
            op: Literal["+", "-"] = "+" if token.kind == "plus" else "-"
            self._position += 1
            node = Binary(op, node, self._term())
            token = self._peek()
        return node

    def _term(self) -> Node:
        node = self._unary()
        token = self._peek()
        while token is not None and token.kind in {"star", "slash"}:
            op: Literal["*", "/"] = "*" if token.kind == "star" else "/"
            self._position += 1
            node = Binary(op, node, self._unary())
            token = self._peek()
        return node

    def _unary(self) -> Node:
        if self._accept("minus"):
            self._enter()
            operand = self._unary()
            self._nesting -= 1
            return Unary(operand)
        return self._power()

    def _power(self) -> Node:
        node = self._atom()
        if self._accept("caret"):
            self._enter()
            exponent = self._unary()
            self._nesting -= 1
            return Binary("^", node, exponent)
        return node

    def _atom(self) -> Node:
        token = self._peek()
        if token is None:
            raise ExpressionError("Invalid expression")
        if token.kind == "number":
            self._position += 1
            return Number(float(token.text))
        if token.kind == "lparen":
            self._position += 1
            self._enter()
            node = self._expression()
            self._nesting -= 1
            self._expect("rparen")
            return node
        if token.kind != "ident":
            raise ExpressionError("Invalid expression")
        self._position += 1
        name = token.text
        if self._accept("lparen"):
            self._enter()
            args: list[Node] = []
            following = self._peek()
            if following is not None and following.kind == "rparen":
                pass
            else:
                while True:
                    args.append(self._expression())
                    if not self._accept("comma"):
                        break
            self._nesting -= 1
            self._expect("rparen")
            if name not in FUNCTION_ARITY:
                raise ExpressionError(f"Unknown function: {name}")
            if len(args) != FUNCTION_ARITY[name]:
                raise ExpressionError(f"Wrong argument count: {name}")
            return Call(name, tuple(args))
        if name in CONSTANTS:
            return Number(CONSTANTS[name])
        if name not in self._symbols:
            raise ExpressionError(f"Unknown symbol: {name}")
        return Symbol(name)


def _children(node: Node) -> tuple[Node, ...]:
    if isinstance(node, Unary):
        return (node.operand,)
    if isinstance(node, Binary):
        return (node.left, node.right)
    if isinstance(node, Call):
        return node.args
    return ()


def _size(node: Node) -> int:
    return 1 + sum(_size(child) for child in _children(node))


def _depth(node: Node) -> int:
    children = _children(node)
    return 1 + max((_depth(child) for child in children), default=0)


def parse(source: str, symbols: frozenset[str]) -> Node:
    if len(source) > MAX_SOURCE_LENGTH:
        raise ExpressionError("Expression too large")
    node = _Parser(_tokenize(source), symbols).parse()
    if _size(node) > MAX_NODES or _depth(node) > MAX_DEPTH:
        raise ExpressionError("Expression too large")
    return node


def _finite(value: float) -> float:
    if not math.isfinite(value):
        raise ExpressionError("Non-finite result")
    return value


def _call(name: str, args: list[float]) -> float:
    if name == "sqrt":
        return math.sqrt(args[0])
    if name == "exp":
        return math.exp(args[0])
    if name == "log":
        return math.log(args[0])
    if name == "log10":
        return math.log10(args[0])
    if name == "sin":
        return math.sin(args[0])
    if name == "cos":
        return math.cos(args[0])
    if name == "tan":
        return math.tan(args[0])
    if name == "abs":
        return abs(args[0])
    if name == "min":
        return min(args)
    if name == "max":
        return max(args)
    return math.pow(args[0], args[1])


def evaluate(node: Node, values: Mapping[str, float]) -> float:
    try:
        if isinstance(node, Number):
            return _finite(node.value)
        if isinstance(node, Symbol):
            if node.name not in values:
                raise ExpressionError(f"Unknown symbol: {node.name}")
            return _finite(float(values[node.name]))
        if isinstance(node, Unary):
            return _finite(-evaluate(node.operand, values))
        if isinstance(node, Binary):
            left = evaluate(node.left, values)
            right = evaluate(node.right, values)
            if node.op == "+":
                return _finite(left + right)
            if node.op == "-":
                return _finite(left - right)
            if node.op == "*":
                return _finite(left * right)
            if node.op == "/":
                if right == 0:
                    raise ExpressionError("Non-finite result")
                return _finite(left / right)
            return _finite(math.pow(left, right))
        return _finite(_call(node.name, [evaluate(arg, values) for arg in node.args]))
    except ExpressionError:
        raise
    except (ArithmeticError, TypeError, ValueError):
        raise ExpressionError("Non-finite result") from None


def free_symbols(node: Node) -> frozenset[str]:
    if isinstance(node, Symbol):
        return frozenset({node.name})
    symbols: set[str] = set()
    for child in _children(node):
        symbols.update(free_symbols(child))
    return frozenset(symbols)
