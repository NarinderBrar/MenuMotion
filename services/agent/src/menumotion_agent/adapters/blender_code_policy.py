"""Bounded static checks for generated Blender build functions; no bpy import on the host."""

import ast

from menumotion_agent.adapters.code_policy import (
    MAX_SERIES,
    code_hash,
    literal_labels,
    normalize,
    numbers,
    numeric_bound,
)
from menumotion_specs.models import CodeScene

BANNED_NAMES = {
    "open",
    "exec",
    "eval",
    "compile",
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
    "import_module",
    "__import__",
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
}
INJECTED_NAMES = {"bpy", "scene", "math", "Vector", "random", "colour", "asset"}
BANNED_ATTRIBUTES = {
    "render",
    "cycles",
    "engine",
    "resolution_x",
    "resolution_y",
    "resolution_percentage",
    "image_settings",
    "file_format",
    "filepath",
    "film_transparent",
    "samples",
    "device",
    "use_denoising",
    "denoiser",
    "use_adaptive_sampling",
    "adaptive_threshold",
    "max_bounces",
    "diffuse_bounces",
    "glossy_bounces",
    "transmission_bounces",
    "caustics_reflective",
    "caustics_refractive",
    "view_settings",
    "display",
    "world",
    "preferences",
    "addons",
    "texts",
    "wm",
    "save",
    "save_as_mainfile",
    "open_mainfile",
    "write",
    "read",
    "load",
    "filepath_raw",
    "app",
    "base_path",
}
CALLS = {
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
    "sin",
    "cos",
    "tan",
    "asin",
    "acos",
    "atan",
    "atan2",
    "sqrt",
    "exp",
    "log",
    "radians",
    "degrees",
    "hypot",
    "floor",
    "ceil",
    "pi",
    "tau",
    "Vector",
    "colour",
    "new",
    "from_pydata",
    "link",
    "update",
    "append",
    "add",
    "get",
    "to_track_quat",
    "to_euler",
    "keyframe_insert",
    "normalized",
    "cross",
    "dot",
    "lerp",
    "primitive_cube_add",
    "primitive_uv_sphere_add",
    "primitive_cylinder_add",
    "primitive_cone_add",
    "primitive_plane_add",
    "primitive_torus_add",
}
RANDOM_CALLS = {"random", "uniform"}
GLOBAL_CALLS = {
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
    "Vector",
    "colour",
}
DATA_COLLECTIONS = {"materials", "meshes", "objects", "cameras", "lights", "curves", "collections"}
SPLINE_TYPES = {"POLY", "BEZIER", "NURBS"}


def attribute_path(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([node.id, *reversed(parts)])


SERIES_CALLS = {"range", "add"}
SIZE_KEYWORDS = {"num", "size", "stop", "count"}
PRIMITIVE_SIZES = {"segments", "ring_count", "vertices", "major_segments", "minor_segments"}
TRANSFORMS = {"location", "rotation_euler", "scale"}
SHADER_NODES = {
    "ShaderNodeBsdfPrincipled",
    "ShaderNodeOutputMaterial",
    "ShaderNodeEmission",
    "ShaderNodeBsdfGlass",
    "ShaderNodeBsdfTransparent",
    "ShaderNodeMixShader",
}


def check_blender_code(scene: CodeScene) -> list[str]:
    return check_blender_source(
        scene.code,
        scene.code_hash,
        scene.facts,
        assets=frozenset(instance.asset_id for instance in scene.assets),
    )


def check_asset_code(code: str) -> list[str]:
    """Asset builders (plan Phase 7): build_asset(bpy) under the same restrictions,
    with no camera, no on-screen text and no other assets."""
    return check_blender_source(
        code,
        code_hash(code),
        [],
        entry="build_asset",
        arguments=["bpy"],
        require_camera=False,
    )


def asset_calls(code: str) -> set[str]:
    """Asset IDs a scene source requests with literal asset("id") calls."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, RecursionError):
        return set()
    return {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "asset"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }


def check_blender_source(
    code: str,
    declared_hash: str,
    fact_texts: list[str],
    *,
    entry: str = "build_scene",
    arguments: list[str] | None = None,
    require_camera: bool = True,
    assets: frozenset[str] = frozenset(),
) -> list[str]:
    arguments = ["bpy", "scene"] if arguments is None else arguments
    errors: list[str] = []
    if code_hash(code) != declared_hash:
        errors.append("Code hash differs from its source")
    try:
        tree = ast.parse(code)
    except (SyntaxError, RecursionError):
        return [*errors, "Scene must be valid bounded Python"]
    nodes = list(ast.walk(tree))
    if len(nodes) > 16000:
        return [*errors, "Scene exceeds the syntax size limit"]
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    if (
        len(functions) != 1
        or functions[0].name != entry
        or [arg.arg for arg in functions[0].args.args] != arguments
        or functions[0].args.defaults
        or functions[0].args.kw_defaults
        or functions[0].args.vararg
        or functions[0].args.kwarg
        or functions[0].args.posonlyargs
        or functions[0].args.kwonlyargs
        or functions[0].returns
        or any(arg.annotation for arg in functions[0].args.args)
        or functions[0].decorator_list
    ):
        errors.append(f"Define exactly one {entry}({', '.join(arguments)}) function")
    for statement in tree.body:
        if (
            isinstance(statement, ast.FunctionDef)
            or isinstance(statement, ast.Assign)
            and all(isinstance(value, ast.Constant) for value in ast.walk(statement.value))
            or isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            continue
        errors.append(f"Module scope permits only literal constants and {entry}")
    facts = normalize(" ".join(fact_texts))
    known_numbers = numbers(facts)
    labels = literal_labels(nodes)
    parents = {child: parent for parent in nodes for child in ast.iter_child_nodes(parent)}
    bindings: dict[str, int] = {}
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bindings[node.id] = bindings.get(node.id, 0) + 1
    # Inline rows may mix literal labels with Blender object references. Prove
    # only the string column, never evaluate or trust the other fields.
    for node in nodes:
        if (
            isinstance(node, ast.For)
            and isinstance(node.target, (ast.Tuple, ast.List))
            and isinstance(node.iter, (ast.Tuple, ast.List))
            and 0 < len(node.iter.elts) <= 256
        ):
            rows = node.iter.elts
            if not all(
                isinstance(row, (ast.Tuple, ast.List)) and len(row.elts) == len(node.target.elts)
                for row in rows
            ):
                continue
            for index, target in enumerate(node.target.elts):
                if not isinstance(target, ast.Name) or bindings.get(target.id) != 1:
                    continue
                values = [row.elts[index] for row in rows if isinstance(row, (ast.Tuple, ast.List))]
                if not all(
                    isinstance(value, ast.Constant) and isinstance(value.value, str)
                    for value in values
                ):
                    continue
                proven = [
                    value.value
                    for value in values
                    if isinstance(value, ast.Constant) and isinstance(value.value, str)
                ]
                for statement in node.body:
                    for use in ast.walk(statement):
                        if (
                            isinstance(use, ast.Name)
                            and use.id == target.id
                            and isinstance(use.ctx, ast.Load)
                        ):
                            labels[use] = proven
    collections: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            collection_path = attribute_path(node.value)
            if (
                isinstance(target, ast.Name)
                and bindings.get(target.id) == 1
                and collection_path.startswith("bpy.data.")
                and collection_path.count(".") == 2
                and collection_path.rsplit(".", 1)[1] in DATA_COLLECTIONS
            ):
                collections[target.id] = collection_path.rsplit(".", 1)[1]
    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            errors.append("Generated Blender code cannot import modules")
        if isinstance(node, ast.ClassDef):
            errors.append("Generated Blender code cannot define classes")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            node is not functions[0] if functions else True
        ):
            errors.append("Nested helper functions are not allowed")
        if isinstance(
            node,
            (
                ast.AsyncFunctionDef,
                ast.While,
                ast.With,
                ast.AsyncWith,
                ast.AsyncFor,
                ast.Lambda,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
                ast.Try,
                ast.Yield,
                ast.YieldFrom,
                ast.Await,
                ast.Global,
                ast.Nonlocal,
            ),
        ):
            errors.append("Use bounded sequential scene construction only")
        if isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            supported_attribute = isinstance(node, ast.Attribute) and (
                name == "type" or attribute_path(node) == "bpy.context.object"
            )
            if (
                (name in BANNED_NAMES and not supported_attribute)
                # Render settings are reached as attributes (scene.cycles); a local
                # variable that happens to be named `cycles` cannot reach them.
                or (isinstance(node, ast.Attribute) and name in BANNED_ATTRIBUTES)
                or name.startswith("__")
            ):
                errors.append(f"Name is not allowed: {name}")
            if isinstance(node, ast.Attribute) and attribute_path(node).startswith("random."):
                parent = parents.get(node)
                if (
                    name not in RANDOM_CALLS
                    or not isinstance(node.ctx, ast.Load)
                    or not isinstance(parent, ast.Call)
                    or parent.func is not node
                ):
                    errors.append("Use seeded random.random or random.uniform calls directly")
            if isinstance(node.ctx, (ast.Store, ast.Del)) and (
                name in GLOBAL_CALLS
                or name in INJECTED_NAMES
                or isinstance(node, ast.Attribute)
                and name in CALLS
            ):
                errors.append("Injected and drawing names cannot be rebound")
        if isinstance(node, ast.Name) and node.id == "random" and isinstance(node.ctx, ast.Load):
            parent = parents.get(node)
            if not isinstance(parent, ast.Attribute) or parent.value is not node:
                errors.append("The seeded random generator cannot be aliased")
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                if "://" in node.value or ".." in node.value or "\x00" in node.value:
                    errors.append("External paths and URLs are not allowed")
        if isinstance(node, ast.Call):
            if any(keyword.arg is None for keyword in node.keywords):
                errors.append("Expanded keyword arguments are not allowed")
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            )
            random_call = (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "random"
                and name in RANDOM_CALLS
            )
            rebound_call = isinstance(node.func, ast.Name) and name in bindings
            asset_call = isinstance(node.func, ast.Name) and name == "asset"
            if asset_call and not (
                len(node.args) == 1
                and not node.keywords
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value in assets
            ):
                errors.append("asset() takes one literal ID of an asset attached to this scene")
            # Clearing a material's default nodes before adding new ones is the usual
            # Blender idiom: `node_tree.nodes.remove(n)` / `node_tree.links.remove(l)`.
            node_remove = (
                name == "remove"
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr in {"nodes", "links"}
                and len(node.args) == 1
                and not node.keywords
            )
            if (
                name not in CALLS and not random_call and not asset_call and not node_remove
            ) or rebound_call:
                errors.append(f"Call is outside the geometry allowlist: {name or 'indirect call'}")
            if name in SERIES_CALLS:
                sized = [
                    *node.args,
                    *(keyword.value for keyword in node.keywords if keyword.arg in SIZE_KEYWORDS),
                ]
                for value in sized:
                    bound = numeric_bound(value)
                    if bound is not None and abs(bound) > MAX_SERIES:
                        errors.append("Loop and geometry sizes must be bounded")
            if name.startswith("primitive_"):
                for keyword in node.keywords:
                    if keyword.arg in PRIMITIVE_SIZES:
                        bound = numeric_bound(keyword.value)
                        if bound is not None and (bound < 0 or bound > 256):
                            errors.append("Primitive subdivisions must be bounded")
            if name == "keyframe_insert":
                path = next((k.value for k in node.keywords if k.arg == "data_path"), None)
                if node.args and path is None:
                    path = node.args[0]
                if (
                    len(node.args) > 1
                    or not isinstance(path, ast.Constant)
                    or path.value not in TRANSFORMS
                ):
                    errors.append("Keyframes may animate location, rotation_euler or scale only")
            if name == "new":
                kind = next((k.value for k in node.keywords if k.arg == "type"), None)
                if len(node.args) == 1:
                    kind = node.args[0]
                collection = node.func.value if isinstance(node.func, ast.Attribute) else None
                if isinstance(collection, ast.Name) and collection.id in collections:
                    pass  # A single binding to an explicit bpy.data collection.
                elif isinstance(collection, ast.Attribute) and collection.attr == "splines":
                    if not isinstance(kind, ast.Constant) or kind.value not in SPLINE_TYPES:
                        errors.append("Use a supported literal spline type")
                elif isinstance(collection, ast.Name):
                    # An aliased collection may only link two sockets
                    # (links.new(a, b)) or create whitelisted material shader nodes.
                    linking = len(node.args) == 2 and not node.keywords
                    if not linking and (
                        not isinstance(kind, ast.Constant) or kind.value not in SHADER_NODES
                    ):
                        errors.append("Only material shader nodes may be created")
                elif not isinstance(collection, ast.Attribute) or collection.attr not in {
                    "materials",
                    "meshes",
                    "objects",
                    "cameras",
                    "lights",
                    "curves",
                    "collections",
                    "nodes",
                    "links",
                }:
                    errors.append(
                        "Create geometry and materials through their explicit bpy collections"
                    )
                if isinstance(collection, ast.Attribute) and collection.attr == "nodes":
                    if not isinstance(kind, ast.Constant) or kind.value not in SHADER_NODES:
                        errors.append("Only material shader nodes may be created")
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Attribute):
            if node.targets[0].attr in BANNED_ATTRIBUTES:
                errors.append("Generated code cannot change engine, samples or output settings")
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(
                isinstance(part, ast.Attribute) and part.attr == "body"
                for target in targets
                for part in ast.walk(target)
            ):
                if (
                    not isinstance(node, ast.Assign)
                    or not all(isinstance(target, ast.Attribute) for target in targets)
                    or not labels.get(node.value)
                ):
                    errors.append("On-screen text must be a literal from locked facts")
                else:
                    for label_value in labels[node.value]:
                        text = normalize(label_value)
                        if text not in facts or not numbers(text) <= known_numbers:
                            errors.append("On-screen text and numbers must come from locked facts")
    if require_camera and (
        not functions
        or not any(
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Attribute)
            and node.targets[0].attr == "camera"
            for node in ast.walk(functions[0])
        )
    ):
        errors.append("The build function must assign scene.camera")
    return list(dict.fromkeys(errors))[:20]
