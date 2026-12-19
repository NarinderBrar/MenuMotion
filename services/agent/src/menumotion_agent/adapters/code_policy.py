"""Bounded static checks for generated Manim; this module never executes scene code."""

import ast
import hashlib
import math
import re

from menumotion_specs.models import CodeScene

IMPORTS = {"manim", "numpy", "math", "random"}
BANNED = {
    "os",
    "sys",
    "subprocess",
    "pathlib",
    "shutil",
    "socket",
    "requests",
    "urllib",
    "builtins",
    "io",
    "pickle",
    "marshal",
    "ctypes",
    "inspect",
    "importlib",
    "multiprocessing",
    "threading",
    "resource",
    "signal",
    "atexit",
    "logging",
    "file_writer",
    "renderer",
    "scene_file_writer",
    "background_image",
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
    "hasattr",
    "type",
    "object",
    "super",
    "help",
    "dir",
    "memoryview",
    "ImageMobject",
    "SVGMobject",
    "Code",
    "config",
    "tempconfig",
    "load",
    "save",
    "loadtxt",
    "savetxt",
    "fromfile",
    "tofile",
    "memmap",
    "ctypeslib",
    "genfromtxt",
    "DataRepository",
    "import_module",
}
TEXT = {"Text", "MarkupText", "Paragraph", "Tex", "MathTex", "Title", "BulletedList"}
NUMBER = re.compile(r"[-+−]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:e[-+]?\d+)?", re.I)
RANGE_DASH = re.compile(r"(?<=\d)[-−–](?=\d)")


def numbers(text: str) -> set[str]:
    """Complete number tokens. A dash between digits is a range ("1-25 wt %" holds 1
    and 25), not a minus sign: 2026-11-26, "25 wt %" was refused against "1-25 wt %"."""
    return set(NUMBER.findall(RANGE_DASH.sub(" ", text)))


CALLS = TEXT | {
    "Circle",
    "Dot",
    "Ellipse",
    "Rectangle",
    "RoundedRectangle",
    "Square",
    "Polygon",
    "Line",
    "DashedLine",
    "DashedVMobject",
    "Arrow",
    "DoubleArrow",
    "Arc",
    "ArcBetweenPoints",
    "Triangle",
    "VGroup",
    "Group",
    "VMobject",
    "Axes",
    "NumberPlane",
    "NumberLine",
    "ValueTracker",
    "SurroundingRectangle",
    "Brace",
    "ManimColor",
    "CubicBezier",
    "Annulus",
    "Sector",
    "Create",
    "Write",
    "FadeIn",
    "FadeOut",
    "Transform",
    "ReplacementTransform",
    "TransformMatchingTex",
    "Indicate",
    "Rotate",
    "Flash",
    "GrowArrow",
    "GrowFromCenter",
    "MoveAlongPath",
    "AnimationGroup",
    "LaggedStart",
    "Succession",
    "Wait",
    "range",
    "enumerate",
    "zip",
    "list",
    "tuple",
    "dict",
    "set",
    "len",
    "sum",
    "min",
    "max",
    "abs",
    "round",
    "float",
    "int",
    "str",
    "sorted",
    "array",
    "linspace",
    "arange",
    "zeros",
    "ones",
    "sin",
    "cos",
    "tan",
    "arcsin",
    "arccos",
    "arctan",
    "arctan2",
    "sqrt",
    "exp",
    "log",
    "log10",
    "clip",
    "seed",
    "uniform",
    "normal",
    "random",
    "choice",
    "add",
    "remove",
    "play",
    "wait",
    "copy",
    "become",
    "move_to",
    "next_to",
    "shift",
    "scale",
    "rotate",
    "stretch",
    "align_to",
    "arrange",
    "arrange_in_grid",
    "to_edge",
    "to_corner",
    "set_color",
    "set_fill",
    "set_stroke",
    "set_opacity",
    "set_z_index",
    "get_center",
    "get_left",
    "get_right",
    "get_top",
    "get_bottom",
    "get_start",
    "get_end",
    "point_from_proportion",
    "put_start_and_end_on",
    "set_points_as_corners",
    "close_path",
    "set_points_smoothly",
    "add_points_as_corners",
    "reverse_points",
    "add_updater",
    "clear_updaters",
    "set_value",
    "get_value",
    "increment_value",
    "c2p",
    "p2c",
    "plot_line_graph",
    "set_sheen",
    "set_sheen_direction",
    "save_state",
    "restore",
    "generate_target",
    "set_width",
    "set_height",
    "set_run_time",
    "append",
    "extend",
    "smooth",
    "linear",
    "there_and_back",
    "rush_into",
    "rush_from",
}
MAX_SERIES = 10_000
SERIES_CALLS = {"range", "arange", "linspace", "zeros", "ones"}
SIZE_KEYWORDS = {"num", "size", "stop"}


def numeric_bound(node: ast.AST, depth: int = 0) -> float | None:
    if depth > 32:
        return math.inf
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            return None
        try:
            constant_value = float(node.value)
        except OverflowError:
            return math.inf
        return constant_value if math.isfinite(constant_value) else math.inf
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = numeric_bound(node.operand, depth + 1)
        if value is None:
            return None
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and isinstance(
        node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
    ):
        left, right = numeric_bound(node.left, depth + 1), numeric_bound(node.right, depth + 1)
        if left is None or right is None:
            return None
        if math.isinf(left) or math.isinf(right):
            return math.inf
        if isinstance(node.op, ast.Pow) and (abs(right) > 64 or abs(left) > 1_000_000):
            return math.inf
        try:
            if isinstance(node.op, ast.Add):
                value = left + right
            elif isinstance(node.op, ast.Sub):
                value = left - right
            elif isinstance(node.op, ast.Mult):
                value = left * right
            elif isinstance(node.op, ast.Div):
                value = left / right
            else:
                value = left**right
            return value if math.isfinite(value) else math.inf
        except (ArithmeticError, ValueError, TypeError):
            return math.inf
    if isinstance(node, (ast.Tuple, ast.List)):
        values = [numeric_bound(element, depth + 1) for element in node.elts]
        return max((abs(value) for value in values if value is not None), default=0.0)
    return None


def code_hash(code: str) -> str:
    return "sha256:" + hashlib.sha256(code.encode()).hexdigest()


def normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def single_string_names(nodes: list[ast.AST]) -> dict[str, str]:
    """Names bound exactly once, by a plain string assignment (FONT = "DejaVu Sans").

    Any other binding of the name (a second assignment, augmented assignment, loop
    target, parameter, deletion, import) makes it unresolvable.
    """
    bindings: dict[str, int] = {}
    values: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bindings[node.id] = bindings.get(node.id, 0) + 1
        elif isinstance(node, ast.arg):
            bindings[node.arg] = bindings.get(node.arg, 0) + 1
        elif isinstance(node, (ast.alias)):
            name = (node.asname or node.name).split(".")[0]
            bindings[name] = bindings.get(name, 0) + 1
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            values[node.targets[0].id] = node.value.value
    return {name: value for name, value in values.items() if bindings.get(name) == 1}


def literal_string(node: ast.AST, fixed: dict[str, str]) -> str | None:
    """A string literal, or a name bound once to one (see single_string_names)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return fixed.get(node.id)
    return None


# A loop value the checker cannot resolve (a zip column such as [BLUE, AMBER]).
UNKNOWN = object()


def literal_labels(nodes: list[ast.AST]) -> dict[ast.AST, list[str]]:
    """Resolve finite literal labels without executing Python or trusting mutable aliases.

    Collections may only be read by indexing or bounded iteration. Any mutation,
    escape to another call, alias, or additional binding makes them unresolvable.
    Loop destructuring supports the ordinary ``for x, label in [...]`` pattern.
    """
    parents = {child: node for node in nodes for child in ast.iter_child_nodes(node)}
    counts: dict[str, int] = {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            counts[node.id] = counts.get(node.id, 0) + 1
        elif isinstance(node, ast.arg):
            counts[node.arg] = counts.get(node.arg, 0) + 1
        elif isinstance(node, ast.alias):
            name = (node.asname or node.name).split(".")[0]
            counts[name] = counts.get(name, 0) + 1
    values: dict[str, list[object]] = {}

    def possible(node: ast.AST, depth: int = 0) -> list[object]:
        if depth > 32:
            return []
        if isinstance(node, ast.Name):
            return values.get(node.id, [])
        if isinstance(node, ast.Subscript):
            containers = possible(node.value, depth + 1)
            result: list[object] = []
            for container in containers:
                if not isinstance(container, (list, tuple)):
                    return []
                if isinstance(node.slice, ast.Constant) and type(node.slice.value) is int:
                    index = node.slice.value
                    if not -len(container) <= index < len(container):
                        return []
                    result.append(container[index])
                else:
                    result.extend(container)
                if len(result) > 256:
                    return []
            return result
        try:
            value = ast.literal_eval(node)
        except (ValueError, TypeError, RecursionError):
            return []
        return [value]

    # Names bound only as loop targets (e.g. `nm` reused by two label loops) take the
    # union of every loop's values, but only if every one of those loops resolved.
    loop_counts: dict[str, int] = {}
    for node in nodes:
        if isinstance(node, (ast.For, ast.comprehension)):
            for part in ast.walk(node.target):
                if isinstance(part, ast.Name):
                    loop_counts[part.id] = loop_counts.get(part.id, 0) + 1
    loop_resolved: dict[str, int] = {}

    def bind(target: ast.AST, candidates: list[object], loop: bool = False) -> None:
        if isinstance(target, ast.Name):
            if any(v is UNKNOWN for v in candidates):
                return
            if counts.get(target.id) == 1:
                values[target.id] = candidates
            elif loop and 1 < counts.get(target.id, 0) == loop_counts.get(target.id):
                values[target.id] = [*values.get(target.id, []), *candidates]
                loop_resolved[target.id] = loop_resolved.get(target.id, 0) + 1
        elif isinstance(target, (ast.Tuple, ast.List)):
            if all(isinstance(v, (list, tuple)) and len(v) == len(target.elts) for v in candidates):
                for index, child in enumerate(target.elts):
                    bind(
                        child,
                        [v[index] for v in candidates if isinstance(v, (tuple, list))],
                        loop,
                    )

    # Read only literal assignments first; assignment aliases and computed strings
    # are deliberately unsupported. Never evaluate the generated source itself.
    for node in nodes:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, TypeError, RecursionError):
                continue
            bind(node.targets[0], [value])

    def remove_escaped_collections() -> None:
        for node in nodes:
            if not isinstance(node, ast.Name) or not isinstance(node.ctx, ast.Load):
                continue
            candidates = values.get(node.id, [])
            if not any(isinstance(v, (list, tuple)) for v in candidates):
                continue
            parent = parents.get(node)
            readonly = (
                isinstance(parent, ast.Subscript)
                and parent.value is node
                and isinstance(parent.ctx, ast.Load)
                or isinstance(parent, ast.For)
                and parent.iter is node
                or isinstance(parent, ast.Call)
                and isinstance(parent.func, ast.Name)
                and parent.func.id in {"enumerate", "zip"}
            )
            # Reject assignments through any depth of an indexed collection.
            ancestor = parent
            outer: ast.AST = node
            while isinstance(ancestor, ast.Subscript):
                if not isinstance(ancestor.ctx, ast.Load):
                    readonly = False
                outer = ancestor
                ancestor = parents.get(ancestor)
            if outer is not node and any(isinstance(v, (list, tuple)) for v in possible(outer)):
                readonly = readonly and (
                    isinstance(ancestor, ast.For)
                    and ancestor.iter is outer
                    or isinstance(ancestor, ast.Call)
                    and isinstance(ancestor.func, ast.Name)
                    and ancestor.func.id in {"enumerate", "zip"}
                )
            if not readonly:
                values.pop(node.id, None)

    remove_escaped_collections()

    def loop_rows(iterator: ast.AST, depth: int = 0) -> list[object]:
        """Rows a `for` header yields. Unresolvable zip columns become UNKNOWN, so only
        the loop names fed by literal columns get values (a safe over-approximation:
        zip can only stop earlier, never add values)."""
        if depth > 4:
            return []
        call = iterator if isinstance(iterator, ast.Call) else None
        if (
            call
            and isinstance(call.func, ast.Name)
            and call.func.id == "enumerate"
            and len(call.args) == 1
            and not call.keywords
        ):
            return list(enumerate(loop_rows(call.args[0], depth + 1)))
        if (
            call
            and isinstance(call.func, ast.Name)
            and call.func.id == "zip"
            and 1 < len(call.args) <= 4
            and not call.keywords
        ):
            # zip over literal columns, e.g. zip([1, 15], ["1", "fifteen percent"]).
            columns: list[list[object] | None] = []
            for arg in call.args:
                found = possible(arg)
                if len(found) == 1 and isinstance(found[0], (list, tuple)) and len(found[0]) <= 256:
                    columns.append(list(found[0]))
                elif isinstance(arg, ast.Call):
                    nested = loop_rows(arg, depth + 1)
                    columns.append(nested or None)
                else:
                    columns.append(None)
            known = [c for c in columns if c is not None]
            if not known:
                return []
            size = min(len(c) for c in known)
            return [tuple(UNKNOWN if c is None else c[row] for c in columns) for row in range(size)]
        rows: list[object] = []
        for source in possible(iterator):
            if isinstance(source, (list, tuple)) and len(source) <= 256:
                rows.extend(source)
        return rows

    for node in nodes:
        if not isinstance(node, ast.For):
            continue
        rows = loop_rows(node.iter)
        if rows and len(rows) <= 256:
            bind(node.target, rows, loop=True)
            remove_escaped_collections()
    for name, total in loop_counts.items():
        if 1 < counts.get(name, 0) == total and loop_resolved.get(name, 0) != total:
            values.pop(name, None)
    remove_escaped_collections()

    def guard(test: ast.AST, name: str, candidate: str) -> bool | None:
        if isinstance(test, ast.Compare) and len(test.ops) == len(test.comparators) == 1:
            if isinstance(test.left, ast.Name) and test.left.id == name:
                try:
                    right = ast.literal_eval(test.comparators[0])
                except (ValueError, TypeError, RecursionError):
                    return None
                op = test.ops[0]
                if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(right, str):
                    return candidate == right if isinstance(op, ast.Eq) else candidate != right
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, (list, tuple, set)):
                    return candidate in right if isinstance(op, ast.In) else candidate not in right
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            found = guard(test.operand, name, candidate)
            return None if found is None else not found
        if isinstance(test, ast.BoolOp):
            found_values = [guard(v, name, candidate) for v in test.values]
            if isinstance(test.op, ast.Or):
                return True if True in found_values else None if None in found_values else False
            return False if False in found_values else None if None in found_values else True
        return None

    def scoped(node: ast.AST, candidates: list[str]) -> list[str]:
        if not isinstance(node, ast.Name):
            return candidates
        child: ast.AST = node
        parent = parents.get(child)
        while parent is not None:
            if isinstance(parent, ast.If) and (child in parent.body or child in parent.orelse):
                expected = child in parent.body
                candidates = [
                    v for v in candidates if guard(parent.test, node.id, v) in (None, expected)
                ]
            child, parent = parent, parents.get(parent)
        return candidates

    return {
        node: scoped(node, [v for v in candidates if isinstance(v, str)])
        for node in nodes
        if (candidates := possible(node)) and all(isinstance(v, str) for v in candidates)
    }


def style_advisories(scene: CodeScene) -> list[str]:
    """Cosmetic differences are review notes, never execution-policy failures."""
    try:
        nodes = list(ast.walk(ast.parse(scene.code)))
    except (SyntaxError, RecursionError):
        return []
    notes = []
    colours = {
        scene.style.background.casefold(),
        scene.style.foreground.casefold(),
        *(colour.casefold() for colour in scene.style.palette),
    }
    fixed = single_string_names(nodes)
    background_set = False
    for node in nodes:
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.fullmatch(r"#[0-9a-fA-F]{6}", node.value)
            and node.value.casefold() not in colours
        ):
            notes.append("Style note: colours differ from the suggested paper palette.")
        if scene.adapter != "manim_code":
            continue
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr == "background_color"
                    and isinstance(target.value, ast.Attribute)
                    and target.value.attr == "camera"
                    and isinstance(target.value.value, ast.Name)
                    and target.value.value.id == "self"
                    and literal_string(node.value, fixed) == scene.style.background
                ):
                    background_set = True
        if isinstance(node, ast.Call):
            name = (
                node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            )
            if name in TEXT and any(
                keyword.arg == "font" and literal_string(keyword.value, fixed) != scene.style.font
                for keyword in node.keywords
            ):
                notes.append("Style note: font differs from the suggested paper font.")
    if scene.adapter == "manim_code" and not background_set:
        notes.append("Style note: background differs from the suggested paper background.")
    return list(dict.fromkeys(notes))[:12]


def simple_value(node: ast.AST) -> bool:
    """A literal, a named constant, or a literal list/tuple of those; never a call."""
    if isinstance(node, (ast.Constant, ast.Name)):
        return True
    if isinstance(node, ast.UnaryOp) and isinstance(node.operand, ast.Constant):
        return True
    if isinstance(node, (ast.List, ast.Tuple)):
        return all(simple_value(item) for item in node.elts)
    return False


def check_code(scene: CodeScene) -> list[str]:
    errors = []
    if code_hash(scene.code) != scene.code_hash:
        errors.append("Code hash differs from its source")
    try:
        tree = ast.parse(scene.code)
    except (SyntaxError, RecursionError):
        return [*errors, "Scene must be valid bounded Python"]
    nodes = list(ast.walk(tree))
    if len(nodes) > 16000:
        return [*errors, "Scene exceeds the syntax size limit"]
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    if (
        len(classes) != 1
        or classes[0].name != "GeneratedScene"
        or not (
            len(classes[0].bases) == 1
            and isinstance(classes[0].bases[0], ast.Name)
            and classes[0].bases[0].id == "Scene"
        )
    ):
        errors.append("Define exactly one GeneratedScene(Scene) class")
    if classes and (
        len(classes[0].body) != 1
        or not isinstance(classes[0].body[0], ast.FunctionDef)
        or classes[0].body[0].name != "construct"
    ):
        errors.append("GeneratedScene must contain only construct(self)")
    for statement in tree.body:
        if isinstance(statement, (ast.Import, ast.ImportFrom, ast.ClassDef)):
            continue
        if isinstance(statement, ast.Assign):
            try:
                ast.literal_eval(statement.value)
                continue
            except (ValueError, TypeError):
                pass
        errors.append("Module scope permits only imports, literal constants and GeneratedScene")
    facts = normalize(" ".join(scene.facts))
    known_numbers = numbers(facts)
    labels = literal_labels(nodes)
    local_names = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    parents = {child: parent for parent in nodes for child in ast.iter_child_nodes(parent)}
    for node in nodes:
        if isinstance(node, ast.Import):
            if any(a.name not in IMPORTS for a in node.names):
                errors.append("Only Manim, NumPy, math and random imports are allowed")
            if any(a.asname in CALLS for a in node.names):
                errors.append("Imports cannot shadow drawing call names")
        if isinstance(node, ast.ImportFrom):
            if node.level or node.module not in IMPORTS:
                errors.append("Only Manim, NumPy, math and random imports are allowed")
            if any(a.name != "*" and a.name not in CALLS for a in node.names):
                errors.append("Imported names must belong to the drawing allowlist")
            if any(a.asname for a in node.names):
                errors.append("Imported drawing names cannot be aliased")
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            parent = parents.get(node)
            harmless_local = (
                isinstance(node, ast.Name)
                and name in local_names
                and not (isinstance(parent, ast.Call) and parent.func is node)
            )
            if (name in BANNED and not harmless_local) or name.startswith("_"):
                errors.append(f"Name is not allowed: {name}")
            if isinstance(node.ctx, (ast.Store, ast.Del)) and name in CALLS:
                errors.append("Drawing call names cannot be rebound")
            parent = parents.get(node)
            if name in TEXT and not (isinstance(parent, ast.Call) and parent.func is node):
                errors.append("Text constructors must be called directly, never aliased")
        if isinstance(node, ast.ClassDef) and (node.decorator_list or node.keywords):
            errors.append("Class decorators and metaclasses are not allowed")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if classes and parents.get(node) is not classes[0]:
                errors.append("Nested helper functions are not allowed")
            if (
                isinstance(node, ast.AsyncFunctionDef)
                or node.decorator_list
                or node.name != "construct"
                or node.args.defaults
                or node.args.kw_defaults
                or node.args.vararg
                or node.args.kwarg
                or node.args.posonlyargs
                or node.args.kwonlyargs
                or [a.arg for a in node.args.args] != ["self"]
                or node.returns
                or any(a.annotation for a in node.args.args)
            ):
                errors.append("Only an undecorated construct(self) method is allowed")
        if isinstance(node, (ast.While, ast.With, ast.AsyncWith, ast.AsyncFor, ast.Lambda)):
            errors.append("Use bounded scene construction without while, with or lambda")
        if isinstance(node, ast.Dict) and any(
            isinstance(key, ast.Constant)
            and key.value in {"include_numbers", "numbers_to_include"}
            and not (isinstance(value, ast.Constant) and value.value is False)
            for key, value in zip(node.keys, node.values, strict=True)
        ):
            errors.append("Automatic numeric labels are not allowed; use locked literal text")
        if isinstance(node, ast.Call):
            if any(k.arg is None for k in node.keywords):
                errors.append("Expanded keyword arguments are not allowed")
            if any(
                k.arg in {"include_numbers", "numbers_to_include"}
                and not (isinstance(k.value, ast.Constant) and k.value.value is False)
                for k in node.keywords
            ):
                errors.append("Automatic numeric labels are not allowed; use locked literal text")
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            )
            if name not in CALLS:
                errors.append(f"Call is outside the drawing allowlist: {name or 'indirect call'}")
            if name in SERIES_CALLS:
                sized = [
                    *node.args,
                    *(keyword.value for keyword in node.keywords if keyword.arg in SIZE_KEYWORDS),
                ]
                for value in sized:
                    bound = numeric_bound(value)
                    if bound is not None and (math.isinf(bound) or abs(bound) > MAX_SERIES):
                        errors.append("Loop and array sizes must be bounded")
            if name in {"Axes", "NumberPlane", "NumberLine"}:
                for keyword in node.keywords:
                    if keyword.arg in {"axis_config", "x_axis_config", "y_axis_config"}:
                        # A plain dict of string keys whose values are literals or named
                        # constants (a colour such as FG). Automatic numbers are refused
                        # separately wherever include_numbers/numbers_to_include appear.
                        config = keyword.value
                        if not (
                            isinstance(config, ast.Dict)
                            and all(
                                isinstance(key, ast.Constant) and isinstance(key.value, str)
                                for key in config.keys
                            )
                            and all(simple_value(value) for value in config.values)
                        ):
                            errors.append(
                                "Axis configuration must be a plain dictionary of literal "
                                "settings and cannot add numeric labels"
                            )
            if name in TEXT:
                if not node.args or any(not labels.get(a) for a in node.args):
                    errors.append("On-screen text must use literal strings from the locked facts")
                else:
                    for label_value in [v for arg in node.args for v in labels[arg]]:
                        text = normalize(label_value)
                        if text not in facts:
                            errors.append("On-screen text is absent from the locked facts")
                        if not numbers(text) <= known_numbers:
                            errors.append(
                                "On-screen numbers must be complete tokens from locked facts"
                            )
            if name in {"Tex", "MathTex"}:
                for label_value in [v for arg in node.args for v in labels.get(arg, [])]:
                    if re.search(
                        r"\\(?:input|include|write|read|openin|openout|usepackage|catcode|csname)",
                        label_value,
                    ):
                        errors.append("External LaTeX commands are not allowed")
    return list(dict.fromkeys(errors))[:20]
