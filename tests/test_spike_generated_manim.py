"""Phase 1 spike checks run without model calls or rendering."""

from pathlib import Path

import pytest
from scripts.spike_generated_manim import fact_issues, find_figure, static_issues

GOOD = """from manim import *
import numpy as np

class Dot3(VMobject):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)

class GeneratedScene(Scene):
    def construct(self):
        self.play(Write(Text("Read noise 25.3 e-", font="DejaVu Sans")))
"""


def test_allowed_scene_code_passes() -> None:
    assert static_issues(GOOD) == []


@pytest.mark.parametrize(
    ("code", "issue"),
    [
        ("import os\nclass GeneratedScene: pass", "Import not allowed: os"),
        ("from subprocess import run\nclass GeneratedScene: pass", "Import not allowed"),
        ("open('x')\nclass GeneratedScene: pass", "Call not allowed: open()"),
        ("x = ImageMobject('p.png')\nclass GeneratedScene: pass", "Name not allowed"),
        ("x = ().__class__\nclass GeneratedScene: pass", "Name not allowed: __class__"),
        ("from manim import *", "Missing class GeneratedScene"),
        ("def (:", "SyntaxError"),
    ],
)
def test_unsafe_or_incomplete_code_is_rejected(code: str, issue: str) -> None:
    assert any(issue in found for found in static_issues(code))


def test_on_screen_numbers_must_come_from_the_paper() -> None:
    assert fact_issues(GOOD, "measured read noise of 25.3 e- per pixel") == []
    assert fact_issues(GOOD, "read noise was low") == [
        "On-screen number '25.3' is not in the paper text"
    ]
    assert fact_issues('s = Text("Step 2")\n', "") == []  # single digits allowed


def test_colours_fonts_and_non_text_strings_are_not_on_screen_facts() -> None:
    code = """
BG = "#14223A"
title = Text("Signal path", color="#1426AF", font="Nimbus Sans")
eq = MathTex(r"\\sigma_{read}", color=ManimColor("#102030"))
key = "panel_2840"
label = Text("Gain 1424")
"""
    assert fact_issues(code, "signal path") == ["On-screen number '1424' is not in the paper text"]


def test_figure_caption_is_found_by_label_on_any_page() -> None:
    pages = ["Intro text.", "Body\nFig. 2. Signal path through\nthe camera.\n\nMore text"]
    found = find_figure(pages, "Figure 2")
    assert (found.page, found.caption) == (2, "Fig. 2. Signal path through the camera.")
    with pytest.raises(ValueError):
        find_figure(pages, "Fig 3")
    # The caption starts at its own line, never at a preceding blank line.
    spaced = ["Text\n\n\n   Fig 1. Photon path.\n\nBody"]
    assert find_figure(spaced, "Fig 1").caption == "Fig 1. Photon path."


def test_scene_must_use_the_art_directors_background_and_palette() -> None:
    from scripts.spike_generated_manim import style_issues

    guide = {"background": "#F7F1E3", "palette": ["#1B4965", "#CA6702", "#5FA8D3"]}
    good = 'self.camera.background_color = "#f7f1e3"\nA = "#1B4965"\nB = "#CA6702"\n'
    assert style_issues(good, guide) == []
    default_look = 'x = Text("t", color=BLUE)\n'
    assert len(style_issues(default_look, guide)) == 2


def test_frame_tone_separates_light_and_dark_scenes(tmp_path: Path) -> None:
    from PIL import Image
    from scripts.spike_generated_manim import frame_tone

    Image.new("RGB", (8, 8), "#F7F1E3").save(tmp_path / "light.png")
    Image.new("RGB", (8, 8), "#0B1626").save(tmp_path / "dark.png")
    assert frame_tone(tmp_path / "light.png")["luminance"] > 0.9
    assert frame_tone(tmp_path / "dark.png")["luminance"] < 0.1
