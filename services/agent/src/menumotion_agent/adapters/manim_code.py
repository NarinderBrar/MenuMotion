"""Generated Manim adapter. Host methods inspect data; execution requires the offline sandbox."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from menumotion_agent.adapters.code_policy import check_code
from menumotion_agent.adapters.harness import RenderFailure
from menumotion_agent.adapters.layout import chunk_frames, storyboard_times, tier_settings
from menumotion_agent.adapters.manim_adapter import MANIM_VERSION, png_matches
from menumotion_agent.adapters.reference import digest
from menumotion_agent.adapters.sdk import Chunk, OutputFile, RenderResult, TemplateDef
from menumotion_specs.models import AdapterName, Check, CodeScene, Estimate, Issue, RenderSpec

# The checker allows these NumPy calls by name, but `from manim import *` (0.22) does
# not export them, so bare `array(...)` passed the checker and then failed with a
# NameError (2026-11-27 owner run, s6). Provide them before the generated code.
NUMPY_NAMES = (
    "array, linspace, arange, zeros, ones, sin, cos, tan, arcsin, arccos, arctan, "
    "arctan2, sqrt, exp, log, log10"
)
PREAMBLE = (
    "import random as menumotion_random\nmenumotion_random.seed({seed})\n"
    "import numpy as menumotion_numpy\nmenumotion_numpy.random.seed({seed})\n"
    f"from numpy import {NUMPY_NAMES}\n"
)
PREAMBLE_LINES = PREAMBLE.count("\n")
BOX = re.compile(r"[\u2500-\u257f]+")


def failure_summary(stderr: str) -> str:
    """The exception line and generated-code line first, then the traceback tail.

    Manim prints a boxed rich traceback; callers keep only the first few hundred
    characters, which used to be box padding with the actual error cut off.
    """
    lines = [" ".join(BOX.sub(" ", line).split()) for line in stderr.splitlines()]
    lines = [line for line in lines if line]
    error = next(
        (line for line in reversed(lines) if re.match(r"^[A-Za-z_.]*(Error|Exception)\b", line)),
        "",
    )
    where = re.findall(r"scene\.py:(\d+)", stderr)
    location = (
        f" (generated code line {int(where[-1]) - PREAMBLE_LINES})"
        if where and int(where[-1]) > PREAMBLE_LINES
        else ""
    )
    tail = " | ".join(lines)[-1200:]
    return (f"{error}{location} | " if error else "") + tail


class ManimCodeAdapter:
    name: AdapterName = "manim_code"

    @property
    def version(self) -> str:
        sources = b"".join(
            Path(__file__).with_name(name).read_bytes()
            for name in (
                "manim_code.py",
                "code_policy.py",
                "sdk.py",
                "harness.py",
                "layout.py",
                "sandbox.py",
            )
        )
        schema = json.dumps(CodeScene.model_json_schema(), sort_keys=True).encode()
        return "manim-code-" + MANIM_VERSION + "+" + hashlib.sha256(sources + schema).hexdigest()

    def catalog(self) -> list[TemplateDef]:
        return [
            TemplateDef(
                name="generated_manim@1",
                params_schema=CodeScene.model_json_schema(),
                description="Generated animation from locked facts and a paper style guide.",
                allowed_labels=("illustration",),
                representative_time=0.5,
                representative_frame="Representative frame from the generated illustration.",
            )
        ]

    def validate(self, spec: RenderSpec) -> list[Issue]:
        errors = []
        if (
            spec.adapter != self.name
            or spec.adapter_version != self.version
            or spec.template != "generated_manim@1"
        ):
            errors.append("Generated Manim adapter, version and template must match")
        if spec.inputs or spec.alpha:
            errors.append("Generated illustrations cannot read files or request transparency")
        tier = tier_settings(spec.quality)
        if list(tier.resolution) != spec.resolution or tier.fps != spec.timing.fps:
            errors.append("Use a supported rendering tier")
        try:
            scene = CodeScene.model_validate(spec.params)
            if scene.adapter != self.name:
                errors.append("Generated payload renderer must match the visual adapter")
            errors.extend(check_code(scene))
        except ValidationError:
            errors.append("Generated scene contract is invalid")
        return [
            Issue(code="generated_code", severity="error", message=message) for message in errors
        ]

    def estimate(self, spec: RenderSpec) -> Estimate:
        return Estimate(
            seconds=spec.timing.frames / spec.timing.fps,
            frames=spec.timing.frames,
            pool="cpu",
            cost_usd=0,
        )

    def plan(self, spec: RenderSpec) -> list[Chunk]:
        if self.validate(spec):
            raise ValueError("Generated scene failed validation")
        step = chunk_frames(spec.resolution)
        return [
            Chunk(spec=spec, start_frame=i, end_frame=min(i + step, spec.timing.frames))
            for i in range(0, spec.timing.frames, step)
        ]

    def render(
        self, chunk: Chunk, inputs: Path, out: Path, on_progress: Callable[[float], None]
    ) -> RenderResult:
        if os.environ.get("MENUMOTION_RENDER_SANDBOX") != "1":
            raise RenderFailure(
                "generated_code_execution", "Generated code runs only in the offline render sandbox"
            )
        if self.validate(chunk.spec):
            raise RenderFailure("render_spec", "Generated scene failed validation")
        scene = CodeScene.model_validate(chunk.spec.params)
        spec = chunk.spec
        with tempfile.TemporaryDirectory(prefix="manim-code-", dir="/tmp") as scratch:
            root = Path(scratch)
            source = root / "scene.py"
            source.write_text(PREAMBLE.format(seed=spec.seed) + scene.code)
            env = {
                "PATH": os.defpath,
                "HOME": "/tmp",
                "LANG": "C.UTF-8",
                # Wide enough that rich does not wrap "scene.py:<line>" in tracebacks.
                "COLUMNS": "200",
                "XDG_CACHE_HOME": str(root / "cache"),
                "TEXMFVAR": str(root / "texmf"),
                "TEXMFCONFIG": str(root / "texmf-config"),
                "PYTHONHASHSEED": str(spec.seed % (2**32)),
            }
            command = [
                sys.executable,
                "-I",
                "-m",
                "manim",
                "render",
                "--disable_caching",
                "--media_dir",
                str(root / "media"),
                "-r",
                f"{spec.resolution[0]},{spec.resolution[1]}",
                "--fps",
                str(spec.timing.fps),
                "-o",
                "scene",
                str(source),
                "GeneratedScene",
            ]
            result = subprocess.run(command, capture_output=True, text=True, timeout=140, env=env)
            videos = list((root / "media").rglob("scene.mp4"))
            if result.returncode or len(videos) != 1:
                raise RenderFailure(
                    "generated_code_execution",
                    "Generated animation failed: " + failure_summary(result.stderr),
                )
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=nw=1:nk=1",
                    str(videos[0]),
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=10,
                env=env,
            )
            duration = float(probe.stdout.strip())
            if abs(duration - scene.duration_s) > max(0.5, scene.duration_s * 0.1):
                raise RenderFailure(
                    "generated_code_duration",
                    "Generated animation does not match the locked duration",
                )
            if spec.quality == "still":
                command = [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-y",
                    "-ss",
                    str(duration * 0.5),
                    "-i",
                    str(videos[0]),
                    "-frames:v",
                    "1",
                    "-pix_fmt",
                    "rgb24",
                    str(out / "frame-000000.png"),
                ]
            else:
                ratio = spec.timing.frames / spec.timing.fps / duration
                filters = (
                    f"setpts={ratio}*PTS,fps={spec.timing.fps},"
                    "tpad=stop_mode=clone:stop_duration=1,"
                    f"select=between(n\\,{chunk.start_frame}\\,{chunk.end_frame - 1})"
                )
                if spec.quality == "storyboard":
                    # One frame from the middle of each ~5 s window (owner, 2026-11-20).
                    last = max(0, round(duration * spec.timing.fps) - 1)
                    indices = [
                        min(last, round(t * spec.timing.fps))
                        for t in storyboard_times(duration, spec.timing.frames)
                    ]
                    filters = "select=" + "+".join(f"eq(n\\,{i})" for i in indices)
                command = [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(videos[0]),
                    "-vf",
                    filters,
                    "-fps_mode",
                    "passthrough",
                    "-frames:v",
                    str(chunk.end_frame - chunk.start_frame),
                    "-start_number",
                    str(chunk.start_frame),
                    "-pix_fmt",
                    "rgb24",
                    str(out / "frame-%06d.png"),
                ]
            subprocess.run(command, capture_output=True, check=True, timeout=20, env=env)
            if spec.quality == "storyboard":
                # The storyboard plays the samples as a slideshow, each held for its window.
                slideshow = [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-y",
                    "-framerate",
                    f"{spec.timing.frames / duration:.6f}",
                    "-start_number",
                    "0",
                    "-i",
                    str(out / "frame-%06d.png"),
                    "-vf",
                    "fps=30,format=yuv420p",
                    "-c:v",
                    "libx264",
                    "-t",
                    f"{duration:.3f}",
                    str(out / "preview.mp4"),
                ]
                subprocess.run(slideshow, capture_output=True, check=True, timeout=30, env=env)
        files = []
        for index in range(chunk.start_frame, chunk.end_frame):
            path = out / f"frame-{index:06}.png"
            data = path.read_bytes()
            if not png_matches(data, spec):
                raise RenderFailure("output_integrity", "Generated frame dimensions differ")
            files.append(
                OutputFile(
                    name=f"frame-{index}", path=path.name, sha256=digest(data), size_bytes=len(data)
                )
            )
        on_progress(1.0)
        return RenderResult(
            files=files,
            logs_digest=digest(b""),
            tool_versions={
                "adapter": self.version,
                "manim": MANIM_VERSION,
                "python": platform.python_version(),
                "code_hash": scene.code_hash,
                "representation": "illustrative",
            },
        )

    def verify(self, result: RenderResult, spec: RenderSpec) -> list[Check]:
        scene = CodeScene.model_validate(spec.params)
        valid = (
            not self.validate(spec)
            and result.tool_versions.get("adapter") == self.version
            and result.tool_versions.get("code_hash") == scene.code_hash
            and 0 < len(result.files) <= chunk_frames(spec.resolution)
        )
        return [
            Check(
                code="generated_code_integrity",
                passed=valid,
                message="Generated source, facts and adapter identities match",
            )
        ]
