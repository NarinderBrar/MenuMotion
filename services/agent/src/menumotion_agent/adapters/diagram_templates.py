"""Reviewed Manim mechanisms and topology-preserving graph animations."""

import math
from typing import Any

from menumotion_agent.adapters.sdk import TemplateDef
from menumotion_specs.models import RenderSpec


def templates() -> list[TemplateDef]:
    text = {"type": "string", "minLength": 1, "maxLength": 40}
    return [
        TemplateDef(
            name="mechanism_sequence@1",
            description="Layered 2D tube/cargo/bubble mechanism with timed stages.",
            representative_time=0.5,
            representative_frame="Layered tube and cargo with a highlighted stage.",
            allowed_labels=("illustration",),
            params_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "mechanism", "stages"],
                "properties": {
                    "title": text,
                    "mechanism": {
                        "type": "string",
                        "enum": ["transport", "binding_release", "propulsion", "cycle"],
                    },
                    "stages": {"type": "array", "items": text, "minItems": 2, "maxItems": 6},
                },
            },
        ),
        TemplateDef(
            name="network_graph@1",
            description="Source nodes and directed edges with a stable layout and timed traversal.",
            representative_time=0.5,
            representative_frame="Stable graph with highlighted traversal and node key.",
            allowed_labels=("illustration", "model_output"),
            params_schema={
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "nodes", "edges"],
                "properties": {
                    "title": text,
                    "nodes": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 8,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["id", "label"],
                            "properties": {"id": text, "label": text},
                        },
                    },
                    "edges": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 24,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["source", "target"],
                            "properties": {"source": text, "target": text},
                        },
                    },
                },
            },
        ),
    ]


def valid_graph(params: dict[str, Any]) -> bool:
    ids = [node["id"] for node in params.get("nodes", [])]
    pairs = [(edge["source"], edge["target"]) for edge in params.get("edges", [])]
    return (
        len(ids) == len(set(ids))
        and len(pairs) == len(set(pairs))
        and all(a in ids and b in ids and a != b for a, b in pairs)
    )


def frame(m: Any, spec: RenderSpec, at: float) -> list[Any]:
    # Manim font sizes are scene units: a fixed size scales with output resolution.
    font = 34

    def label(value: str, scale: float = 1.0) -> Any:
        result = m.Text(value, font="DejaVu Sans", font_size=font * scale, color="#e6edf5")
        if result.width > 13.8:
            raise ValueError("Diagram label does not fit")
        return result

    params: dict[str, Any] = dict(spec.params)
    title = label(str(params["title"])).move_to([0, 3.5, 0])
    if spec.template == "network_graph@1":
        nodes, edges = params["nodes"], params["edges"]
        positions = {
            node["id"]: [
                -2.7 + 2.5 * math.cos(2 * math.pi * i / len(nodes)),
                2.5 * math.sin(2 * math.pi * i / len(nodes)),
                0,
            ]
            for i, node in enumerate(nodes)
        }
        result = [title]
        active = min(len(edges) - 1, int(at * len(edges)))
        for i, edge in enumerate(edges):
            start, end = positions[edge["source"]], positions[edge["target"]]
            result.append(
                m.Arrow(
                    start,
                    end,
                    buff=0.4,
                    stroke_width=4,
                    color="#42d6d0" if i <= active else "#344860",
                    max_tip_length_to_length_ratio=0.08,
                )
            )
            if i == active:
                progress = min(1.0, at * len(edges) - active)
                result.append(
                    m.Dot(
                        [
                            (1 - progress) * a + progress * b
                            for a, b in zip(start, end, strict=True)
                        ],
                        radius=0.08,
                        color="#ffc86b",
                    )
                )
        for i, node in enumerate(nodes):
            circle = m.Circle(
                radius=0.38, color="#69b9e8", fill_color="#173750", fill_opacity=1
            ).move_to(positions[node["id"]])
            text = label(f"{i + 1}. {node['label']}", 0.8)
            if text.width > 5.5:
                raise ValueError("Graph legend exceeds its readable column")
            result.extend(
                [
                    circle,
                    label(str(i + 1)).move_to(circle.get_center()),
                    text.move_to([4, 2.6 - i * 0.72, 0]),
                ]
            )
        return result
    mode, stages = params["mechanism"], params["stages"]
    phase = min(len(stages) - 1, int(at * len(stages)))
    tube = m.VGroup(
        m.RoundedRectangle(
            width=6,
            height=1.8,
            corner_radius=0.16,
            color="#b0c8dc",
            fill_color="#647f94",
            fill_opacity=1,
        ),
        m.Rectangle(width=5.9, height=1.38, color="#344e68", fill_color="#344e68", fill_opacity=1),
        m.Rectangle(width=5.9, height=1.02, color="#c4d1d9", fill_color="#102b3f", fill_opacity=1),
    ).move_to([0, 0.2, 0])
    result = [
        title,
        tube,
        label("Fluid / cargo path", 0.8).move_to([0, -1.25, 0]),
        m.Arrow([5.8, 0.2, 0], [-5.8, 0.2, 0], stroke_width=2, color="#40a8cb", buff=0),
    ]
    for i in range(5):
        t = (at * 1.6 + i / 5) % 1
        x, y = 5.3 - 10.6 * t, 0.2 + 0.2 * math.sin(i * 2.4)
        if mode == "binding_release":
            x, y = 4.7 - 4 * math.sin(at * math.pi) ** 2 + 0.3 * (i % 2), 0.2 + 0.26 * (i - 2)
        result.append(
            m.Circle(radius=0.14, color="#fcd098", fill_color="#e7a14b", fill_opacity=1).move_to(
                [x, y, 0]
            )
        )
    for i in range(5):
        t = (at * 2.8 + i / 5) % 1
        bubble = m.Circle(radius=0.08 + 0.18 * t, color="#99e7f4", stroke_width=2)
        bubble.move_to([-3.4 - 2.4 * t, 0.2 + 0.35 * math.sin(i * 2), 0]).set_opacity(1 - t)
        result.append(bubble)
    if mode == "propulsion":
        tube.shift(m.RIGHT * (at - 0.5))
        result.append(m.Arrow([-1, -2.1, 0], [2, -2.1, 0], color="#ffd071", stroke_width=5))
    result.append(label(f"{phase + 1}. {stages[phase]}", 0.95).move_to([0, -2.4, 0]))
    for i in range(len(stages)):
        result.append(
            m.Circle(
                radius=0.07, color="#5ce0d3" if i <= phase else "#40536b", fill_opacity=1
            ).move_to([(i - (len(stages) - 1) / 2) * 0.65, -3.25, 0])
        )
    return result
