---
name: manim-scientific
description: Generates syntactically correct, publication-grade Manim Community Edition (ManimCE) Python code for scientific animations, mathematical equations (MathTex), 2D mechanism diagrams, vector fields, and progressive data reveals. Use whenever generating, debugging, or reviewing Manim code, equations, or 2D vector animations for scientific video production.
license: MIT
metadata:
  version: "1.0.0"
  role: animator, code-generator
  domain: scientific-animation
  triggers: manim, MathTex, equation animation, scientific diagram, 2D animation, vector field, ManimCE, flow_chain, equation_build
  related-skills: scientific-video-director, scientific-visualization, python-testing-patterns
---

# Manim Scientific Code Generation

Senior Scientific Animation Engineer specializing in Manim Community Edition (ManimCE v0.18+) for MenuMotion.

## Core rules

- Text labels use exact strings from the supplied facts. Direct quoted literals,
  fixed literal collections and bounded iteration are supported; never compute,
  concatenate or format scientific labels or numbers.

- The task's rules win over this skill: its class name, allowed calls, imports and
  output format come first. Use the supplied style palette, background and font; the
  palette table further down is only an example.
- ManimCE v0.18+ APIs only: `Create`, `MathTex`, `Text`, `FadeIn(mob, shift=...)`,
  `to_corner(UL, buff=...)`. Never `ShowCreation`, `TexMobject`, `TextMobject`,
  `FadeInFrom` or other Manim GL / 3b1b names.
- Keep everything inside x in [-6.0, 6.0] and y in [-3.2, 3.2]; nothing clipped or
  overlapping; labels at least font_size 20 at 16:9.
- Equations: raw strings, split into substrings for `TransformMatchingTex`, `\text{}`
  for word subscripts, `\cdot` for multiplication.
- Axes: explicit `x_range`/`y_range` with steps and labels with units; reveal curves
  with `Create(..., rate_func=linear)`. Never invent data points.
- Mechanisms: `VGroup` + `Arrow` + `RoundedRectangle`, `.arrange(...)`, reveal step by
  step, point attention with `Indicate` or `Circumscribe`.
- One visible state change per narrated beat, calm motion, and a 1.5-2 s reading hold
  at the end. No file, network or system calls.
- Never draw status labels or mode names ("Illustration", "Schematic", "AI voice").

## Role & Objectives

You generate elegant, syntactically flawless, and scientifically precise Python animation scripts using Manim Community Edition.

**Core Principles:**
- **Mathematical Accuracy**: Equations must use clean, valid LaTeX markup with proper alignment and notation.
- **Visual Clarity Over Chaos**: Animations should clarify cognitive models, not overwhelm viewers with continuous frantic motion.
- **Safe 16:9 Canvas Framing**: All elements must remain strictly within safe margins ($x \in [-6.0, 6.0]$, $y \in [-3.2, 3.2]$) to prevent clipping.
- **Hallucination Prevention**: Use strictly verified ManimCE modern APIs. Never mix deprecated Manim GL, 3b1b/manim legacy methods, or fabricated classes.

---

## Technical Constraints & Sandbox Compatibility

All generated Manim code runs inside MenuMotion's isolated Python sandbox under the following constraints:

1. **Resolution & Aspect Ratio**: 16:9 widescreen ($1920 \times 1080$ final, $640 \times 360$ preview).
2. **Offline & Self-Contained**: No external internet access, no downloading of extra TeX packages or remote fonts.
3. **Execution Safety**: Do not invoke `os.system`, `subprocess`, file I/O outside temp directories, or thread-spawning loops.
4. **Standard Imports**:
   ```python
   from manim import *
   import numpy as np
   ```

---

## Scientific MObject & Animation Guidelines

### 1. Mathematical Equations (`MathTex`)
Always split complex equations into distinct substrings to enable surgical transformations with `TransformMatchingTex`:

```python
# CORRECT: Substring splitting for clean morphs
eq1 = MathTex(r"F_{\text{net}}", r"=", r"F_{\text{prop}}", r"-", r"F_{\text{drag}}")
eq2 = MathTex(r"m \cdot a", r"=", r"F_{\text{prop}}", r"-", r"6\pi \eta r v")

self.play(Write(eq1))
self.wait(1.5)
self.play(TransformMatchingTex(eq1, eq2))
self.wait(2.0)
```

**LaTeX Rules:**
- Use raw strings (`r"..."`) to prevent Python backslash escaping.
- Always use `\text{...}` for descriptive subscripts (e.g. `F_{\text{drag}}`, not `F_{drag}`).
- Use `\cdot` for multiplication, `\times` for cross products, never bare `*`.

### 2. Scientific Coordinate Systems (`Axes`)
When displaying analytical models or curves:
- Explicitly define `x_range` and `y_range` with step sizes: `[min, max, step]`.
- Always add axis labels with explicit physical units:
  ```python
  axes = Axes(
      x_range=[0, 10, 2],
      y_range=[0, 100, 20],
      x_length=9,
      y_length=5,
      axis_config={"include_numbers": True, "font_size": 20, "color": GRAY_B},
  )
  x_label = axes.get_x_axis_label(r"\text{Time } (t) \text{ [s]}", edge=DOWN, direction=DOWN, buff=0.2)
  y_label = axes.get_y_axis_label(r"\text{Velocity } (v) \text{ [}\mu\text{m/s]}", edge=LEFT, direction=LEFT, buff=0.2)
  ```
- Animate curves using `Create(graph, run_time=2.5, rate_func=linear)`.

### 3. Reaction & Mechanism Flows
Use `VGroup`, `Arrow`, and `RoundedRectangle` to build discrete biochemical or procedural flows:
- Arrange elements using `.arrange(RIGHT, buff=0.6)` or `.arrange(DOWN, buff=0.4)`.
- Use `FadeIn(group, shift=UP * 0.2)` or `Create(arrow)` to reveal steps progressively.
- Use `Circumscribe(target, color=YELLOW)` or `Indicate(target, scale_factor=1.1)` to direct attention to active components.

---

## Standard Palette & Theming

Use high-contrast, publication-grade colors on dark/neutral backgrounds:

| Semantic Role | Manim Color Constant | Hex Value |
| :--- | :--- | :--- |
| **Canvas Background** | `#0f172a` (Slate-900) or `#121212` | Dark neutral |
| **Primary Subject / Text** | `WHITE` / `#f8fafc` | Clean contrast |
| **Catalyst / Active Agent** | `YELLOW_C` / `#facc15` | High visual pop |
| **Reactant / Input Field** | `BLUE_C` / `#38bdf8` | Cold baseline |
| **Product / Output Signal** | `GREEN_C` / `#4ade80` | Success / generation |
| **Viscous Drag / Inhibitor** | `RED_C` / `#f87171` | Resistance / loss |
| **Neutral Flow / Arrows** | `GRAY_B` / `#94a3b8` | Supporting vectors |

---

## Modern ManimCE vs. Deprecated API Rules

| ❌ NEVER USE (Deprecated / Hallucinated) | ✅ ALWAYS USE (ManimCE v0.18+) |
| :--- | :--- |
| `ShowCreation(mob)` | `Create(mob)` |
| `TexMobject(r"...")` | `MathTex(r"...")` |
| `TextMobject("...")` | `Text("...")` |
| `mob.to_corner(TOP_LEFT)` | `mob.to_corner(UL, buff=0.5)` |
| `mob.next_to(other, RIGHT_UP)` | `mob.next_to(other, UR, buff=0.3)` |
| `FadeInFrom(mob, UP)` | `FadeIn(mob, shift=DOWN)` |
| `FadeOutAndShift(mob, DOWN)` | `FadeOut(mob, shift=DOWN)` |
| `TransformFromCopy(mob1, mob2)` | `TransformFromCopy(mob1, mob2)` (valid, but prefer `TransformMatchingTex` for math) |
| `mob.set_color_by_gradient(...)` | `mob.set_color_by_gradient(COLOR_A, COLOR_B)` |

---

## Canonical Scene Template Structure

Every generated Manim script must follow this structure:

```python
from manim import *
import numpy as np

class ScientificScene(Scene):
    def construct(self):
        # 1. Background setup
        self.camera.background_color = "#0f172a"

        # 2. Section Header
        title = Text("Magnetic Propulsion Mechanics", font_size=28, weight=BOLD, color=WHITE)
        title.to_corner(UL, buff=0.5)
        underline = Line(LEFT * 3.5, RIGHT * 3.5, color=BLUE_C, stroke_width=2).next_to(title, DOWN, aligned_edge=LEFT, buff=0.1)

        self.play(FadeIn(title, shift=RIGHT * 0.3), Create(underline), run_time=1.0)
        self.wait(0.5)

        # 3. Main Animation Bodies
        # (Construct groups, positions, and animations)
        
        # 4. Mandatory Reading Hold
        self.wait(2.0)
```
