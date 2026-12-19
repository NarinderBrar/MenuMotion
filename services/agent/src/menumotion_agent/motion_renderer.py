"""Detailed 2D rendering of the exact approved sketch actions, streamed to ffmpeg."""

import importlib
import math
import subprocess
from pathlib import Path
from typing import Any

from menumotion_api.planner.animatic import MotionSketch

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def sample(sketch: MotionSketch, at: float) -> list[dict[str, Any]]:
    values = {obj.id: {**obj.model_dump(), "scale": 1.0, "opacity": 1.0} for obj in sketch.objects}
    for track in sketch.tracks:
        left = track.keys[0]
        value = left.value
        for right in track.keys[1:]:
            if at <= left.at:
                break
            if at <= right.at:
                value = left.value + (right.value - left.value) * (at - left.at) / (
                    right.at - left.at
                )
                break
            value, left = right.value, right
        values[track.target][track.property] = value
    return list(values.values())


def lines(text: str, limit: int = 34) -> list[str]:
    result, line = [], ""
    for word in text.split():
        if line and len(line + " " + word) > limit:
            result.append(line)
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        result.append(line)
    return result


class MotionRenderer:
    def __init__(
        self,
        sketch: MotionSketch,
        width: int,
        height: int,
        title: str,
        figures: dict[str, Path] | None = None,
    ):
        self.image: Any = importlib.import_module("PIL.Image")
        self.draw: Any = importlib.import_module("PIL.ImageDraw")
        self.font: Any = importlib.import_module("PIL.ImageFont")
        self.sketch, self.width, self.height, self.title = sketch, width, height, title
        self.figures = {}
        for key, path in (figures or {}).items():
            with self.image.open(path) as source:
                if source.width * source.height > 16_000_000:
                    raise ValueError("Figure exceeds the pixel limit")
                self.figures[key] = source.convert("RGBA")
        self.label_font = self.font.truetype(FONT, max(16, round(width * 0.019)))
        self.title_font = self.font.truetype(FONT, max(20, round(width * 0.026)))
        self.beat_font = self.font.truetype(FONT, max(16, round(width * 0.019)))
        self.background = self.image.new("RGBA", (width, height), "#f2f6fa")
        painter = self.draw.Draw(self.background)
        for y in range(height):
            shade = round(248 - y / height * 12)
            painter.line((0, y, width, y), fill=(shade - 5, shade - 2, shade, 255))
        painter.line(
            (width * 0.04, height * 0.12, width * 0.96, height * 0.12), fill="#b8c7d5", width=2
        )
        painter.text((width * 0.04, height * 0.045), title, font=self.title_font, fill="#152f46")

    def frame(self, at: float) -> Any:
        frame = self.background.copy()
        painter = self.draw.Draw(frame)
        labels = []
        occupied = []
        for obj in sample(self.sketch, at):
            scale = obj["scale"]
            w = max(2, round(obj["width"] / 100 * self.width * scale))
            h = max(2, round(obj["height"] / 100 * self.height * 0.89 * scale))
            x, y = obj["x"] / 100 * self.width, obj["y"] / 100 * self.height * 0.89
            stroke = max(2, round(self.width / 480))
            ink = "#087fa4" if obj["accent"] else "#234b66"
            layer = self.image.new("RGBA", (w + stroke * 6, h + stroke * 6), (0, 0, 0, 0))
            pen = self.draw.Draw(layer)
            box = (stroke * 3, stroke * 3, w + stroke * 3, h + stroke * 3)
            if obj["shape"] == "figure":
                source = self.figures[obj["figure_id"]].copy()
                source.thumbnail((w, h), self.image.Resampling.LANCZOS)
                pen.rounded_rectangle(box, radius=10, fill="white", outline="#8da6ba", width=stroke)
                layer.alpha_composite(
                    source, ((layer.width - source.width) // 2, (layer.height - source.height) // 2)
                )
            elif obj["shape"] in {"line", "arrow"}:
                a, b = (box[0], box[1]), (box[2], box[3])
                pen.line((a, b), fill=ink, width=stroke)
                if obj["shape"] == "arrow":
                    angle = math.atan2(b[1] - a[1], b[0] - a[0])
                    length = max(10, self.width * 0.012)
                    pen.polygon(
                        [
                            b,
                            (
                                b[0] - length * math.cos(angle - 0.5),
                                b[1] - length * math.sin(angle - 0.5),
                            ),
                            (
                                b[0] - length * math.cos(angle + 0.5),
                                b[1] - length * math.sin(angle + 0.5),
                            ),
                        ],
                        fill=ink,
                    )
            else:
                fill = {
                    "metal": "#afc4d3",
                    "glass": "#d9f4fb",
                    "fluid": "#7bcbdc",
                    "particle": "#eeb455",
                    "field": "#aad9ec",
                }.get(obj["detail"], "#c9e2ee")
                if obj["shape"] == "circle":
                    diameter = min(w, h)
                    cx, cy = layer.width // 2, layer.height // 2
                    box = (
                        cx - diameter // 2,
                        cy - diameter // 2,
                        cx + diameter // 2,
                        cy + diameter // 2,
                    )
                    pen.ellipse(box, fill=fill, outline=ink, width=stroke)
                    pen.ellipse(
                        (
                            box[0] + diameter * 0.17,
                            box[1] + diameter * 0.15,
                            box[0] + diameter * 0.37,
                            box[1] + diameter * 0.35,
                        ),
                        fill="#ffffffb0",
                    )
                else:
                    radius = (
                        min(w, h) // 2 if obj["shape"] == "capsule" else max(5, round(w * 0.04))
                    )
                    pen.rounded_rectangle(box, radius=radius, fill=fill, outline=ink, width=stroke)
                    if obj["detail"] in {"metal", "glass", "fluid"}:
                        pen.line(
                            (
                                box[0] + w * 0.12,
                                box[1] + h * 0.25,
                                box[2] - w * 0.12,
                                box[1] + h * 0.25,
                            ),
                            fill="#ffffffc0",
                            width=max(2, stroke),
                        )
                        pen.line(
                            (
                                box[0] + w * 0.12,
                                box[1] + h * 0.77,
                                box[2] - w * 0.12,
                                box[1] + h * 0.77,
                            ),
                            fill="#48758b80",
                            width=max(2, stroke),
                        )
            layer = layer.rotate(
                -obj["rotation"], resample=self.image.Resampling.BICUBIC, expand=True
            )
            if obj["opacity"] < 1:
                layer.putalpha(
                    layer.getchannel("A").point(
                        lambda v, opacity=obj["opacity"]: round(v * opacity)
                    )
                )
            frame.alpha_composite(layer, (round(x - layer.width / 2), round(y - layer.height / 2)))
            if obj["opacity"] > 0.1:
                occupied.append(
                    (
                        x - layer.width / 2,
                        y - layer.height / 2,
                        x + layer.width / 2,
                        y + layer.height / 2,
                    )
                )
                labels.append((obj, x, y, h, ink))
        for obj, x, y, h, ink in labels:
            label = "\n".join(lines(obj["label"], 26))
            anchor = "la" if obj["x"] < 15 else "ra" if obj["x"] > 85 else "ma"
            position = (x, y + h / 2 + 12)
            chosen = None
            for offset in [0, 1.5, 3, -3, -4.5]:
                candidate = (x, position[1] + offset * self.label_font.size)
                box = painter.multiline_textbbox(
                    candidate, label, font=self.label_font, anchor=anchor, align="center", spacing=4
                )
                if (
                    box[0] >= 10
                    and box[2] <= self.width - 10
                    and box[1] > self.height * 0.13
                    and box[3] < self.height * 0.88
                    and not any(
                        box[0] < right and box[2] > left and box[1] < bottom and box[3] > top
                        for left, top, right, bottom in occupied
                    )
                ):
                    chosen = (candidate, box)
                    break
            if chosen:
                position, box = chosen
                occupied.append(box)
                if abs(position[1] - (y + h / 2 + 12)) > 5:
                    painter.line((x, y + h / 2, x, position[1] - 5), fill="#8ca8b8", width=2)
            painter.multiline_text(
                position,
                label,
                font=self.label_font,
                fill=ink,
                anchor=anchor,
                align="center",
                spacing=4,
            )
        beat = next(
            (beat.text for beat in reversed(self.sketch.beats) if beat.at <= at),
            self.sketch.description,
        )
        painter.rounded_rectangle(
            (self.width * 0.03, self.height * 0.89, self.width * 0.97, self.height * 0.99),
            radius=12,
            fill="#ffffffed",
            outline="#cbd7e0",
            width=2,
        )
        painter.multiline_text(
            (self.width / 2, self.height * 0.915),
            "\n".join(lines(beat, 88)),
            font=self.beat_font,
            fill="#173c55",
            anchor="ma",
            align="center",
        )
        return frame.convert("RGB")


def encode_motion(
    path: Path, renderer: MotionRenderer, duration: float, fps: int, footer: Any, ai_voice: bool
) -> None:
    """One frame at a time: no giant PNG sequence or replay of a frozen plate.

    `footer` is the evidence strip for review renders, or None for a clean final render.
    """
    height = renderer.height + (footer.height if footer is not None else 0)
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-threads",
        "1",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{renderer.width}x{height}",
        "-framerate",
        str(fps),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "1",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    with path.with_suffix(".log").open("wb") as log:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log
        )
        assert process.stdin is not None
        try:
            count = round(duration * fps)
            for index in range(count):
                picture = renderer.frame(index / max(1, count - 1))
                frame = renderer.image.new("RGB", (renderer.width, height))
                frame.paste(picture)
                if footer is not None:
                    frame.paste(footer, (0, renderer.height))
                if ai_voice:
                    renderer.draw.Draw(frame).text(
                        (renderer.width * 0.9, 12),
                        "AI voice",
                        font=renderer.label_font,
                        fill="#173c55",
                    )
                process.stdin.write(frame.tobytes())
            process.stdin.close()
            if process.wait(timeout=120) != 0:
                raise ValueError("Motion video encoding failed")
        except BaseException:
            process.kill()
            process.wait()
            raise
