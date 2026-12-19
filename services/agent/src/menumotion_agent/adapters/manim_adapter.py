"""Reviewed offline Manim templates. Importing this module never imports Manim."""

import hashlib
import importlib
import math
import platform
import re
import struct
from collections.abc import Callable
from functools import partial
from importlib.metadata import version
from pathlib import Path
from typing import Any

from menumotion_agent.adapters.layout import (
    MAX_INPUT_BYTES,
    TEXT_BOXES,
    TEXT_LINES,
    TEXT_SCALE,
    callout_edge_offsets,
    chunk_frames,
    equation_checks,
    layout_checks,
    tier_settings,
    wrap,
)
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk, OutputFile, RenderResult, TemplateDef
from menumotion_specs.models import AdapterName, Check, Estimate, Issue, RenderSpec

MANIM_VERSION = "0.22.1"
MAX_TIMELINE_FRAMES = 1800


def template_catalog() -> list[TemplateDef]:
    string = {"type": "string"}
    definitions: list[tuple[str, str, dict[str, Any], list[str], str, str, tuple[Any, ...]]] = [
        (
            "title_card@1",
            "none",
            {
                "title": {**string, "minLength": 1, "maxLength": 120},
                "subtitle": {**string, "maxLength": 160},
            },
            ["title"],
            "Introduce a topic with a title and optional subtitle.",
            "Finished title and subtitle, fully visible.",
            ("illustration",),
        ),
        (
            "concept_sketch@1",
            "none",
            {
                "title": {**string, "minLength": 1, "maxLength": 120},
                "shot": {**string, "maxLength": 200},
                "elements": {
                    "type": "array",
                    "items": {**string, "minLength": 1, "maxLength": 40},
                    "minItems": 1,
                    "maxItems": 6,
                },
                "camera": {**string, "maxLength": 40},
            },
            ["title", "shot", "elements"],
            "Storyboard a planned 3D shot with labelled sketch elements.",
            "Complete concept sketch; 3D comes later.",
            ("illustration",),
        ),
        (
            "flow_chain@1",
            "none",
            {
                "items": {"type": "array", "items": string, "minItems": 2, "maxItems": 6},
            },
            ["items"],
            "Show an ordered chain of concepts.",
            "Complete chain with every item visible.",
            ("illustration",),
        ),
        (
            "stage_sequence@1",
            "none",
            {
                "title": {**string, "maxLength": 100},
                "stages": {
                    "type": "array",
                    "items": {**string, "minLength": 1, "maxLength": 60},
                    "minItems": 2,
                    "maxItems": 6,
                },
            },
            ["stages"],
            "Show a step-by-step process as numbered stages from left to right.",
            "Every numbered stage and arrow visible.",
            ("illustration",),
        ),
        (
            "figure_callout@1",
            "figure",
            {
                "figure_id": string,
                "motion": {"enum": ["none", "guided"]},
                "region": {
                    "description": "Normalized [left, top, width, height] of the highlighted area",
                    "type": "array",
                    "minItems": 4,
                    "maxItems": 4,
                    "items": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "callouts": {"type": "array", "items": string, "maxItems": 4},
            },
            ["figure_id"],
            "Highlight a supplied figure with callouts.",
            "Author figure with all callouts and the selected region visible.",
            ("recorded_data", "model_output", "illustration"),
        ),
        (
            "equation_build@1",
            "equation",
            {"equation_id": string},
            ["equation_id"],
            "Build a supplied equation step by step.",
            "Fully assembled equation with all terms visible.",
            ("model_output", "illustration"),
        ),
    ]
    from menumotion_agent.adapters import equation_actions, linear_model_actions, pipeline_actions
    from menumotion_agent.adapters.cargo_actions import template as cargo_template
    from menumotion_agent.adapters.diagram_templates import templates
    from menumotion_agent.adapters.image_compare import template as comparison_template
    from menumotion_agent.adapters.native_microscopy import template as microscopy_template

    return (
        [
            cargo_template(),
            comparison_template(),
            equation_actions.template(),
            microscopy_template(),
            linear_model_actions.template(),
            pipeline_actions.template(),
        ]
        + templates()
        + [
            TemplateDef.model_validate(
                {
                    "name": name,
                    "data": data,
                    "description": description,
                    "representative_time": 1.0,
                    "representative_frame": frame,
                    "allowed_labels": labels,
                    "params_schema": {
                        "type": "object",
                        "properties": properties,
                        "required": required,
                        "additionalProperties": False,
                    },
                }
            )
            for name, data, properties, required, description, frame, labels in definitions
        ]
    )


def schema_accepts(value: object, schema: dict[str, Any]) -> bool:
    """Small closed-schema validator for precisely the catalog vocabulary."""
    if "anyOf" in schema:
        return any(schema_accepts(value, option) for option in schema["anyOf"])
    if "enum" in schema and value not in schema["enum"]:
        return False
    if "type" not in schema:
        return "enum" in schema
    kind = schema["type"]
    if kind == "null":
        return value is None
    if kind == "integer":
        return type(value) is int and schema.get("minimum", value) <= value <= schema.get(
            "maximum", value
        )
    if kind == "object":
        if not isinstance(value, dict):
            return False
        properties = schema["properties"]
        return (
            set(value) <= set(properties)
            and set(schema["required"]) <= set(value)
            and all(schema_accepts(v, properties[k]) for k, v in value.items())
        )
    if kind == "string":
        return isinstance(value, str) and schema.get("minLength", 0) <= len(value) <= schema.get(
            "maxLength", len(value)
        )
    if kind == "array":
        return (
            isinstance(value, list)
            and schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value))
            and all(schema_accepts(v, schema["items"]) for v in value)
        )
    if kind == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
            and schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf)
        )
    return False


def png_matches(data: bytes, spec: RenderSpec) -> bool:
    return (
        len(data) >= 33
        and data[:8] == b"\x89PNG\r\n\x1a\n"
        and data[8:16] == b"\x00\x00\x00\rIHDR"
        and list(struct.unpack("!II", data[16:24])) == spec.resolution
        and data[24:29] == bytes((8, 6 if spec.alpha else 2, 0, 0, 0))
    )


MANIM_PX_PER_FONT_UNIT = 1.81

# Entrance timing for build-up templates. Every group is fully visible by
# REVEAL_FRACTION of the scene, then the finished state holds while narration ends.
REVEAL_START_S = 0.3
REVEAL_FRACTION = 0.6
FADE_S = 0.7
ENTER_SHIFT = 0.35  # scene units each group rises while it fades in
CAMERA_PUSH = 0.03  # slow zoom-in over the whole scene
SAFE_WIDTH, SAFE_HEIGHT = 14.4, 7.6  # of the 16x9 frame
MAX_FIT_SCALE = 1.35
BACKGROUND_TOP, BACKGROUND_BOTTOM = "#16243b", "#0a111e"
GLOW_COLOR = "#38bdf8"


def smoothstep(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def reveal_alpha(index: int, count: int, t: float, duration: float) -> float:
    """Eased 0..1 entrance of group `index` of `count` at time `t` of a `duration` scene.

    Entrances are spread evenly so the last group is fully in by REVEAL_FRACTION of
    the scene (never only on the final frame).
    """
    if duration <= 0 or count <= 0:
        return 1.0
    fade = min(FADE_S, duration * 0.15)
    end = max(fade, duration * REVEAL_FRACTION)
    first = min(REVEAL_START_S, end - fade)
    span = end - fade - first
    begin = first + (span * index / (count - 1) if count > 1 else 0.0)
    return smoothstep((t - begin) / fade)


def fit_scale(width: float, height: float) -> float:
    """Scale that grows small layouts toward the safe area; never shrinks."""
    if width <= 0 or height <= 0:
        return 1.0
    return max(1.0, min(MAX_FIT_SCALE, SAFE_WIDTH / width, SAFE_HEIGHT / height))


ACTION_KITS: dict[str, Callable[[], Any]] = {
    name: partial(importlib.import_module, f"menumotion_agent.adapters.{module}")
    for name, module in (
        ("cargo_transport@1", "cargo_actions"),
        ("equation_explain@1", "equation_actions"),
        ("linear_model_explain@1", "linear_model_actions"),
        ("pipeline_trace@1", "pipeline_actions"),
    )
}


def action_provenance(spec: RenderSpec) -> dict[str, str]:
    """Plan identity recorded with, and rechecked against, every action-kit render."""
    if spec.template not in ACTION_KITS:
        return {}
    from menumotion_agent.adapters.cargo_actions import ASSET_VERSION
    from menumotion_specs.canonical import content_hash

    return {
        **({"cargo_kit": ASSET_VERSION} if spec.template == "cargo_transport@1" else {}),
        "action_plan": content_hash(spec.params),
        "representation": "simplified" if spec.quality == "preview" else "reviewed",
    }


class FigureCamera:
    """Per-frame camera over an author figure (rich video plan C).

    Wraps the static figure_callout layout: the figure is wiped in, then cropped and
    zoomed to one panel per callout, then shown whole with every callout. Pixels are
    only cropped and scaled, never altered.
    """

    def __init__(self, m: Any, spec: RenderSpec, inputs: Path, groups: list[Any]) -> None:
        from menumotion_agent.adapters import figure_motion as fm

        Image = importlib.import_module("PIL.Image")

        self.m, self.fm = m, fm
        self.motion = spec.params.get("motion")
        self.image = groups[0]
        region = spec.params.get("region")
        self.box = groups[1] if isinstance(region, list) else None
        self.callouts = groups[2 if self.box is not None else 1 :]
        with Image.open(inputs / "figure") as source:
            self.pixels = importlib.import_module("numpy").asarray(source.convert("RGB"))
        ink = self.pixels.min(axis=2) < 235
        panels = fm.detect_panels(ink.mean(axis=1).tolist(), ink.mean(axis=0).tolist())
        target = tuple(float(str(v)) for v in region) if isinstance(region, list) else None
        self.targets = [
            fm.frame_box(item)
            for item in fm.focus_targets(
                panels,
                max(1, len(self.callouts)) if self.motion == "guided" else len(self.callouts),
                target,  # type: ignore[arg-type]
            )
        ]

    def _crop(self, box: tuple[float, float, float, float], fraction: float) -> Any:
        height, width = self.pixels.shape[:2]
        left, top, w, h = box
        x0, y0 = int(left * width), int(top * height)
        x1 = max(x0 + 1, round((left + w * fraction) * width))
        y1 = max(y0 + 1, round((top + h) * height))
        picture = self.m.ImageMobject(self.pixels[y0:y1, x0:x1])
        picture.stretch_to_fit_width(self.image.width * fraction)
        picture.stretch_to_fit_height(self.image.height)
        picture.move_to(
            [self.image.get_left()[0] + picture.width / 2, self.image.get_center()[1], 0]
        )
        return picture

    def frame(self, t: float, duration: float, still: bool) -> list[Any]:
        if self.motion == "none":
            return [self.image, *([self.box] if self.box is not None else []), *self.callouts]
        fm, m = self.fm, self.m
        box, active = (fm.FULL, None) if still else fm.camera(t, duration, self.targets)
        if self.motion == "guided" and t >= duration * 0.9:
            box, active = fm.FULL, None
        fraction = fm.wipe_fraction(t, duration, still)
        shown: list[Any] = []
        if fraction > 0.01:
            shown.append(self._crop(box, fraction))
        frame_color = "#fde68a" if active is not None else "#334155"
        shown.append(
            m.SurroundingRectangle(
                self.image, buff=0.06, color=frame_color, stroke_width=3 if active else 1.5
            )
        )
        if self.box is not None and box == fm.FULL and fraction >= 1.0:
            shown.append(self.box)
        for index, callout in enumerate(self.callouts):
            alpha = fm.callout_alpha(index, t, duration, len(self.callouts), still)
            if alpha <= 0.0:
                continue
            if active is not None and index != active:
                alpha *= 0.55  # the callout being explained stays brightest
            shown.append(callout if alpha >= 1.0 else callout.copy().fade(1.0 - alpha))
        return shown


class ManimAdapter:
    name: AdapterName = "manim"

    def __init__(self) -> None:
        self._output: Path | None = None
        self._range: tuple[int, int] | None = None

    @property
    def version(self) -> str:
        sources = MANIM_VERSION.encode() + b"".join(
            path.name.encode() + path.read_bytes()
            for path in (
                Path(__file__).with_name(name)
                for name in (
                    "manim_adapter.py",
                    "diagram_templates.py",
                    "cargo_actions.py",
                    "equation_actions.py",
                    "linear_model_actions.py",
                    "pipeline_actions.py",
                    "figure_motion.py",
                    "image_compare.py",
                    "native_microscopy.py",
                    "scientific_image_inputs.py",
                    "registered_overlay.py",
                    "layout.py",
                    "sdk.py",
                    "harness.py",
                    "reference.py",
                )
            )
        )
        return "manim-" + MANIM_VERSION + "+" + hashlib.sha256(sources).hexdigest()

    def catalog(self) -> list[TemplateDef]:
        return template_catalog()

    def validate(self, spec: RenderSpec) -> list[Issue]:
        template = next((t for t in self.catalog() if t.name == spec.template), None)
        tier = tier_settings(spec.quality)
        valid = (
            spec.adapter == self.name
            and spec.adapter_version == self.version
            and template is not None
            and spec.results_ref is None
            and spec.resolution == list(tier.resolution)
            and spec.timing.fps == tier.fps
            and 1 <= spec.timing.frames <= MAX_TIMELINE_FRAMES
            and (spec.quality != "still" or spec.timing.frames == 1)
        )
        if template is not None:
            expected = (
                ["figure", "comparison"]
                if spec.template == "image_compare@1"
                else ["source"]
                if spec.template == "native_microscopy@1"
                else []
                if template.data == "none"
                else [template.data]
            )
            valid = (
                valid
                and schema_accepts(spec.params, template.params_schema)
                and [v.name for v in spec.inputs] == expected
                and all(v.visibility == "private" for v in spec.inputs)
            )
        if not valid:
            return [
                Issue(
                    code="manim_spec",
                    severity="error",
                    message="Unsupported Manim specification, tier or input bindings",
                )
            ]
        if spec.template == "image_compare@1":
            from menumotion_agent.adapters.image_compare import validate_plan

            try:
                return [
                    Issue(code="image_comparison", severity="error", message=message)
                    for message in validate_plan(spec)
                ]
            except ValueError as error:
                return [
                    Issue(
                        code="image_comparison",
                        severity="error",
                        message=str(error).splitlines()[0],
                    )
                ]
        if spec.template == "native_microscopy@1":
            from menumotion_agent.adapters.native_microscopy import (
                validate_plan as validate_microscopy_plan,
            )

            try:
                return [
                    Issue(code="native_microscopy", severity="error", message=message)
                    for message in validate_microscopy_plan(spec, require_bound=True)
                ]
            except ValueError as error:
                return [
                    Issue(
                        code="native_microscopy",
                        severity="error",
                        message=str(error).splitlines()[0],
                    )
                ]
        if spec.template in ACTION_KITS:
            return [
                Issue(code=c.code, severity="error", message=c.message)
                for c in ACTION_KITS[spec.template]().checks(spec)
                if not c.passed
            ]
        if spec.template == "network_graph@1":
            from menumotion_agent.adapters.diagram_templates import valid_graph

            if not valid_graph(spec.params):
                return [
                    Issue(
                        code="graph_topology",
                        severity="error",
                        message="Graph edges must reference unique existing nodes",
                    )
                ]
        return [
            Issue(code=c.code, severity="error", message=c.message)
            for c in layout_checks(spec)
            if not c.passed
        ]

    def estimate(self, spec: RenderSpec) -> Estimate:
        return Estimate(
            seconds=10.0 + spec.timing.frames * 2.0,
            frames=spec.timing.frames,
            pool="cpu",
            cost_usd=0.0,
        )

    def plan(self, spec: RenderSpec) -> list[Chunk]:
        if self.validate(spec):
            raise ValueError("Invalid Manim specification")
        return [
            Chunk(
                spec=spec,
                start_frame=start,
                end_frame=min(start + chunk_frames(spec.resolution), spec.timing.frames),
            )
            for start in range(0, spec.timing.frames, chunk_frames(spec.resolution))
        ]

    def read_inputs(self, spec: RenderSpec, inputs: Path) -> dict[str, bytes]:
        if self.validate(spec):
            raise ValueError("Invalid Manim specification")
        expected = {v.name for v in spec.inputs}
        if {p.name for p in inputs.iterdir()} - {"request.json"} != expected:
            raise ValueError("Undeclared or missing input files")
        values = {}
        for item in spec.inputs:
            path = inputs / item.name
            if (
                path.is_symlink()
                or not path.is_file()
                or not 0 < path.stat().st_size <= MAX_INPUT_BYTES
            ):
                raise ValueError("Input must be a bounded regular file")
            data = path.read_bytes()
            if digest(data) != item.sha256:
                raise ValueError("Input digest differs")
            if spec.template == "native_microscopy@1":
                from menumotion_agent.adapters.native_microscopy import (
                    MicroscopyBinding,
                    decode_source,
                )

                decode_source(MicroscopyBinding.model_validate(spec.params), data)
            elif item.name == "equation":
                if any(not c.passed for c in equation_checks(data.decode("utf-8"))):
                    raise ValueError("Invalid equation")
                if spec.template == "equation_explain@1":
                    from menumotion_agent.adapters.equation_actions import EquationPlan, term_errors

                    # The sandbox rechecks the split against the bytes it actually received.
                    if term_errors(EquationPlan.model_validate(spec.params), data.decode("utf-8")):
                        raise ValueError("Equation terms differ from the cited expression")
                if spec.template == "linear_model_explain@1":
                    from menumotion_agent.adapters.linear_model_actions import (
                        ModelPlan,
                        source_errors,
                    )

                    if source_errors(ModelPlan.model_validate(spec.params), data.decode("utf-8")):
                        raise ValueError("Model coefficients differ from the cited equation")
            else:
                if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
                    raise ValueError("Figure must be PNG")
                width, height = struct.unpack("!II", data[16:24])
                if not 0 < width * height <= 16_000_000 or not width or not height:
                    raise ValueError("Figure dimensions exceed limit")
            values[item.name] = data
        if spec.template == "image_compare@1":
            from menumotion_agent.adapters.image_compare import decode

            images = decode(values)
            from menumotion_agent.adapters.image_compare import Comparison
            from menumotion_agent.adapters.registered_overlay import geometry

            registration = Comparison.model_validate(spec.params).registration
            if registration is not None:
                geometry(registration, {k: v.size for k, v in images.items()})
        return values

    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult:
        if chunk.end_frame - chunk.start_frame > chunk_frames(chunk.spec.resolution):
            raise ValueError("Manim chunk exceeds frame limit")
        values = self.read_inputs(chunk.spec, inputs)
        # Lazy import keeps catalog, validation, cache keys and host tests independent
        # of Manim and its native dependencies. No input chooses Python code.
        m = importlib.import_module("manim")
        if m.__version__ != MANIM_VERSION:
            raise ValueError("Manim runtime differs from pinned version")
        spec = chunk.spec
        tier = tier_settings(spec.quality)
        files: list[OutputFile] = []
        adapter = self
        out.mkdir(parents=True, exist_ok=True)

        from menumotion_agent.adapters.image_compare import ComparisonView, provenance
        from menumotion_agent.adapters.native_microscopy import (
            MicroscopyView,
        )
        from menumotion_agent.adapters.native_microscopy import (
            decode as decode_microscopy,
        )
        from menumotion_agent.adapters.native_microscopy import (
            provenance as microscopy_provenance,
        )

        comparison = ComparisonView(m, spec, values) if spec.template == "image_compare@1" else None
        microscopy = (
            MicroscopyView(m, spec, decode_microscopy(spec, values)["source"])
            if spec.template == "native_microscopy@1"
            else None
        )

        def construct(scene: Any) -> None:
            from menumotion_agent.adapters.diagram_templates import frame as diagram_frame

            # Action kits (cargo, equation, pipeline) draw each frame from one typed plan.
            kit = ACTION_KITS[spec.template]() if spec.template in ACTION_KITS else None
            action_kit = kit is not None
            detailed = spec.template in {"mechanism_sequence@1", "network_graph@1"}
            still = spec.quality == "still"
            groups = (
                []
                if detailed or action_kit or comparison or microscopy
                else adapter._objects(m, spec, inputs, values)
            )
            figure = (
                FigureCamera(m, spec, inputs, groups)
                if spec.template == "figure_callout@1"
                else None
            )
            # Fit is measured once on the finished layout so it never jitters.
            finished = m.Group(
                *(
                    comparison.frame(spec.timing.frames - 1)
                    if comparison
                    else microscopy.frame(spec.timing.frames - 1)
                    if microscopy
                    else kit.frame(m, spec, 1.0)
                    if kit is not None
                    else diagram_frame(m, spec, 1.0)
                    if detailed
                    else groups
                )
            )
            center = finished.get_center()
            fit = fit_scale(finished.width, finished.height)
            if action_kit or comparison or microscopy:
                center, fit = m.ORIGIN, 1.0
            backdrop = adapter._backdrop(m, spec)
            duration = spec.timing.frames / spec.timing.fps
            for frame in range(chunk.start_frame, chunk.end_frame):
                scene.clear()
                # Absolute timeline positioning makes independently rendered chunks
                # identical. The representative (still) frame is the completed state.
                t = frame / spec.timing.fps
                progress = 1.0 if still else min(1.0, (frame + 1) / spec.timing.frames)
                if comparison:
                    shown = comparison.frame(frame)
                elif microscopy:
                    shown = microscopy.frame(frame)
                elif kit is not None:
                    shown = kit.frame(m, spec, 1.0 if still else frame / (spec.timing.frames - 1))
                elif detailed:
                    shown = diagram_frame(m, spec, 0.5 if still else progress)
                elif figure is not None:
                    shown = figure.frame(t, duration, still)
                else:
                    shown = []
                    for index, group in enumerate(groups):
                        alpha = 1.0 if still else reveal_alpha(index, len(groups), t, duration)
                        if alpha <= 0.0:
                            continue
                        if alpha < 1.0:
                            group = group.copy().fade(1.0 - alpha)
                            group.shift(m.DOWN * ENTER_SHIFT * (1.0 - alpha))
                        shown.append(group)
                # A figure scene moves its own camera; others get a slow push-in.
                push = (
                    1.0
                    if still or figure is not None or action_kit or comparison or microscopy
                    else 1.0 + CAMERA_PUSH * smoothstep(t / duration)
                )
                content = m.Group(*shown).copy() if shown else None
                if content is not None:
                    content.scale(fit * push, about_point=center).shift(-center)
                scene.add(*backdrop, *([content] if content is not None else []))
                scene.renderer.update_frame(scene)
                image = scene.renderer.camera.get_image().convert("RGBA" if spec.alpha else "RGB")
                name = f"frame-{frame:06}.png"
                image.save(out / name, format="PNG", compress_level=9)
                data = (out / name).read_bytes()
                files.append(
                    OutputFile(
                        name=f"frame-{frame}", path=name, sha256=digest(data), size_bytes=len(data)
                    )
                )
                on_progress((frame - chunk.start_frame + 1) / (chunk.end_frame - chunk.start_frame))

        # A fixed reviewed Scene class, never exec/eval/generated source.
        scene_class = type("ReviewedScene", (m.Scene,), {"construct": construct})
        with m.tempconfig(
            {
                "renderer": "cairo",
                "pixel_width": spec.resolution[0],
                "pixel_height": spec.resolution[1],
                "frame_rate": tier.fps,
                "frame_width": 16.0,
                "frame_height": 9.0,
                "background_color": "#f6f1e6" if spec.template == "concept_sketch@1" else "#101827",
                "background_opacity": 0.0 if spec.alpha else 1.0,
                "write_to_movie": False,
                "save_last_frame": False,
                "disable_caching": True,
                "media_dir": "/tmp/manim",
                "text_dir": "/tmp/manim/texts",
                "tex_dir": "/tmp/manim/Tex",
                "verbosity": "ERROR",
            }
        ):
            scene = scene_class(random_seed=spec.seed)
            scene.render()
        self._output, self._range = out, (chunk.start_frame, chunk.end_frame)
        action_versions = action_provenance(spec)
        return RenderResult(
            files=files,
            tool_versions={
                "adapter": self.version,
                **action_versions,
                **(
                    provenance(
                        spec, comparison.sizes, list(range(chunk.start_frame, chunk.end_frame))
                    )
                    if comparison
                    else {}
                ),
                **(
                    microscopy_provenance(
                        spec,
                        microscopy.image.size,
                        list(range(chunk.start_frame, chunk.end_frame)),
                    )
                    if microscopy
                    else {}
                ),
                "manim": m.__version__,
                "python": platform.python_version(),
                "pillow": importlib.import_module("PIL").__version__,
                "numpy": importlib.import_module("numpy").__version__,
                "pycairo": version("pycairo"),
                "manimpango": version("manimpango"),
            },
            logs_digest=digest(b""),
        )

    def _backdrop(self, m: Any, spec: RenderSpec) -> list[Any]:
        """Static vertical gradient with a soft central glow, so frames are never flat."""
        if spec.alpha or spec.template == "concept_sketch@1":
            return []
        fill = m.Rectangle(width=16.2, height=9.2, stroke_width=0)
        fill.set_fill([BACKGROUND_TOP, BACKGROUND_BOTTOM], opacity=1)
        fill.set_sheen_direction(m.DOWN)
        # Many faint layers approximate a radial falloff without visible rings.
        glow = [
            m.Circle(
                radius=7.0 - 0.45 * step, stroke_width=0, fill_color=GLOW_COLOR, fill_opacity=0.008
            )
            for step in range(12)
        ]
        return [fill, *glow]

    def _objects(
        self, m: Any, spec: RenderSpec, inputs: Path, values: dict[str, bytes]
    ) -> list[Any]:
        # Layout minima are glyph heights in output pixels. Manim font_size is not pixels:
        # measured with DejaVu Sans in manim 0.22.1, one font_size unit renders about
        # 1.81 px tall at 1080p (font_size 48 -> 87 px), and glyphs then average 0.54 em.
        pixels = tier_settings(spec.quality).min_font
        font = pixels * (1080 / spec.resolution[1]) / MANIM_PX_PER_FONT_UNIT
        width_px, height_px = spec.resolution
        units_per_px = m.config.frame_width / width_px

        def text(value: str, role: str = "title", scale: float = 1.0) -> Any:
            box_width, box_height = TEXT_BOXES[role](width_px, height_px)
            lines = wrap(value, box_width, pixels * scale)
            if lines is None or len(lines) > TEXT_LINES[role]:
                raise ValueError("Text does not fit at minimum legible size")
            mobject = m.Text(
                "\n".join(lines),
                font="DejaVu Sans",
                font_size=font * scale,
                color="#302d28" if spec.template == "concept_sketch@1" else m.WHITE,
            )
            too_tall = role.startswith("sketch_") and (mobject.height > box_height * units_per_px)
            if mobject.width > box_width * units_per_px or too_tall:
                # The glyph-width estimate was optimistic (wide letters): refuse, never overflow.
                raise ValueError("Text does not fit at minimum legible size")
            return mobject

        if spec.template == "concept_sketch@1":
            ink = "#302d28"
            frame = m.DashedVMobject(m.Rectangle(width=15, height=8.4, color=ink))
            groups = [
                frame,
                text(str(spec.params["title"]), "sketch_title").move_to([0, 3.15, 0]),
            ]
            if spec.params["shot"]:
                groups.append(text(str(spec.params["shot"]), "sketch_shot").move_to([0, 1, 0]))
            elements = spec.params["elements"]
            assert isinstance(elements, list)
            nodes = []
            for index, label in enumerate(elements):
                node = m.VGroup(
                    m.RoundedRectangle(width=4.6, height=1.3, corner_radius=0.18, color=ink),
                    text(str(label), "sketch_element"),
                ).move_to([(index % 3 - 1) * 4.8, -0.95 - (index // 3) * 1.5, 0])
                nodes.append(node)
            # Connections stay behind the outlined nodes and their labels.
            links = [
                m.Line(a.get_right(), b.get_left(), color=ink, stroke_width=1)
                if index != 2
                else m.Line(a.get_bottom(), b.get_top(), color=ink, stroke_width=1)
                for index, (a, b) in enumerate(zip(nodes, nodes[1:], strict=False))
            ]
            groups.extend([*links, *nodes])
            if spec.params.get("camera"):
                groups.append(
                    text("Camera: " + str(spec.params["camera"]), "sketch_camera").move_to(
                        [-5.2, -3.7, 0]
                    )
                )
            groups.append(
                text("CONCEPT SKETCH · 3D comes later", "sketch_tag").move_to([2.4, -3.7, 0])
            )
            return groups
        if spec.template == "title_card@1":
            title = text(str(spec.params["title"]), scale=TEXT_SCALE["title"])
            if spec.params.get("subtitle"):
                subtitle = text(str(spec.params["subtitle"]), "subtitle")
                m.VGroup(title, subtitle).arrange(m.DOWN, buff=0.5)
                return [title, subtitle]
            return [title]
        if spec.template == "flow_chain@1":
            items = spec.params["items"]
            assert isinstance(items, list)
            nodes = [
                m.VGroup(
                    m.RoundedRectangle(width=12, height=0.8, corner_radius=0.12),
                    text(str(v), "flow"),
                )
                for v in items
            ]
            m.VGroup(*nodes).arrange(m.DOWN, buff=0.4)
            groups = [nodes[0]]
            for previous, node in zip(nodes, nodes[1:], strict=False):
                groups.extend(
                    [
                        m.Arrow(previous.get_bottom(), node.get_top(), buff=0.03, stroke_width=2),
                        node,
                    ]
                )
            return groups
        if spec.template == "stage_sequence@1":
            stages = spec.params["stages"]
            assert isinstance(stages, list)
            count = len(stages)
            step = 14.0 / count
            groups = []
            if spec.params.get("title"):
                groups.append(text(str(spec.params["title"]), "stage_title").move_to([0, 3.1, 0]))
            accent = "#7dd3fc"
            circles = []
            for index, label in enumerate(stages):
                x = -7.0 + step * (index + 0.5)
                circle = m.Circle(radius=0.45, color=accent, stroke_width=4).move_to([x, 0.9, 0])
                number = m.Text(str(index + 1), font="DejaVu Sans", font_size=font * 1.4)
                number.set_color(accent).move_to(circle.get_center())
                caption = text(str(label), f"stage_label_{count}").next_to(
                    circle, m.DOWN, buff=0.45
                )
                circles.append(circle)
                if index:
                    groups.append(
                        m.Arrow(
                            circles[index - 1].get_right(),
                            circle.get_left(),
                            buff=0.12,
                            stroke_width=3,
                            color=accent,
                        )
                    )
                groups.append(m.VGroup(circle, number, caption))
            return groups
        if spec.template == "equation_build@1":
            equation = m.MathTex(values["equation"].decode("utf-8"), font_size=font)
            if equation.width > 13.5 or equation.height > 7.0:
                raise ValueError("Equation does not fit at minimum legible size")
            # Minimum size is a floor: grow the equation to fill the safe area (at most 3x).
            equation.scale(min(3.0, 12.0 / equation.width, 5.0 / equation.height))
            return list(equation[0])
        figure = m.ImageMobject(str(inputs / "figure"))
        figure.scale(min(10.0 / figure.width, 7.0 / figure.height)).shift(m.LEFT * 2)
        groups = [figure]
        region = spec.params.get("region")
        if isinstance(region, list):
            x, y, width, height = (float(str(v)) for v in region)
            box = m.Rectangle(
                width=figure.width * width, height=figure.height * height, color=m.YELLOW
            )
            box.move_to(
                figure.get_corner(m.UL)
                + m.RIGHT * figure.width * (x + width / 2)
                + m.DOWN * figure.height * (y + height / 2)
            )
            groups.append(box)
        # Preserve region targets; otherwise distribute targets along the near figure edge.
        target = groups[-1].get_right() if len(groups) > 1 else figure.get_right()
        callouts = spec.params.get("callouts", [])
        assert isinstance(callouts, list)
        offsets = callout_edge_offsets(len(callouts), figure.height)
        for index, label in enumerate(callouts):
            caption = text(str(label), "callout").move_to(
                m.RIGHT * 5.5 + m.UP * (2.5 - index * 1.6)
            )
            endpoint = (
                target if isinstance(region, list) else figure.get_right() + m.UP * offsets[index]
            )
            arrow = m.Arrow(caption.get_left(), endpoint, buff=0.1, color=m.YELLOW)
            groups.append(m.VGroup(caption, arrow))
        return groups

    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
        frames = [item.path for item in result.files]
        valid = (
            bool(frames)
            and len(frames) <= chunk_frames(spec.resolution)
            and result.tool_versions.get("adapter") == self.version
            and result.tool_versions.get("manim") == MANIM_VERSION
        )
        valid = valid and all(
            result.tool_versions.get(key) == value for key, value in action_provenance(spec).items()
        )
        indices = [int(p[6:-4]) for p in frames if re.fullmatch(r"frame-[0-9]{6}\.png", p)]
        valid = (
            valid
            and len(indices) == len(frames)
            and bool(indices)
            and indices == list(range(indices[0], indices[0] + len(indices)))
            and indices[-1] < spec.timing.frames
            and (spec.quality != "still" or indices == [0])
        )
        if spec.template == "image_compare@1":
            from menumotion_agent.adapters.image_compare import verify_provenance

            valid = valid and verify_provenance(spec, result.tool_versions, indices)
        if spec.template == "native_microscopy@1":
            from menumotion_agent.adapters.native_microscopy import verify_provenance

            valid = valid and verify_provenance(spec, result.tool_versions, indices)
        if self._range is not None:
            valid = valid and frames == [f"frame-{f:06}.png" for f in range(*self._range)]
        if self._output is not None:
            for item in result.files:
                path = self._output / item.path
                if Path(item.path).name != item.path or path.is_symlink() or not path.is_file():
                    valid = False
                    continue
                data = path.read_bytes()
                valid = (
                    valid
                    and png_matches(data, spec)
                    and len(data) == item.size_bytes
                    and digest(data) == item.sha256
                )
        return [
            *(ACTION_KITS[spec.template]().checks(spec) if spec.template in ACTION_KITS else []),
            *layout_checks(spec),
            Check(
                code="manim_outputs",
                passed=valid,
                message="Manim frame count, identity, signatures and dimensions checked",
            ),
        ]
