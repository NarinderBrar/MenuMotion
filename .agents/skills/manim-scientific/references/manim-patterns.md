# Production Manim Patterns for Scientific Animation

This guide provides tested, copy-pasteable patterns for common scientific animation requirements in ManimCE.

---

## Pattern 1: Multi-Step Equation Derivation with Alignment

```python
from manim import *

class EquationDerivationScene(Scene):
    def construct(self):
        self.camera.background_color = "#0f172a"

        # Step 1: Base physical balance
        eq1 = MathTex(
            r"m \frac{dv}{dt}", r"=", r"F_{\text{thrust}}", r"-", r"F_{\text{drag}}",
            font_size=36
        )
        eq1.move_to(UP * 1.5)

        # Step 2: Expand drag term (Stokes drag)
        eq2 = MathTex(
            r"m \frac{dv}{dt}", r"=", r"F_{\text{thrust}}", r"-", r"6\pi \eta r v",
            font_size=36
        )
        eq2.move_to(UP * 1.5)

        # Step 3: Terminal velocity condition (dv/dt = 0)
        eq3 = MathTex(
            r"0", r"=", r"F_{\text{thrust}}", r"-", r"6\pi \eta r v_{\text{term}}",
            font_size=36
        )
        eq3.next_to(eq2, DOWN, buff=0.8)

        # Step 4: Solved terminal velocity
        eq4 = MathTex(
            r"v_{\text{term}}", r"=", r"\frac{F_{\text{thrust}}}{6\pi \eta r}",
            font_size=40, color=YELLOW_C
        )
        eq4.next_to(eq3, DOWN, buff=0.8)
        box = SurroundingRectangle(eq4, color=BLUE_C, buff=0.2, stroke_width=2)

        # Animation sequence
        self.play(Write(eq1), run_time=1.5)
        self.wait(1.5)
        self.play(TransformMatchingTex(eq1, eq2), run_time=1.2)
        self.wait(1.5)
        self.play(FadeIn(eq3, shift=DOWN * 0.3), run_time=1.0)
        self.wait(1.5)
        self.play(Write(eq4), Create(box), run_time=1.2)
        self.wait(2.5)  # Reading hold
```

---

## Pattern 2: 2D Biochemical Reaction / Flow Chain

```python
from manim import *

class ReactionPathwayScene(Scene):
    def construct(self):
        self.camera.background_color = "#0f172a"

        def create_block(title_text, subtitle_text, color):
            box = RoundedRectangle(corner_radius=0.15, height=1.4, width=2.4, color=color, fill_opacity=0.15)
            t1 = Text(title_text, font_size=18, weight=BOLD, color=WHITE).move_to(box.get_top() + DOWN * 0.35)
            t2 = Text(subtitle_text, font_size=13, color=GRAY_B).move_to(box.get_bottom() + UP * 0.35)
            return VGroup(box, t1, t2)

        b1 = create_block("Substrate", "H2O2 Fuel", BLUE_C)
        b2 = create_block("Catalyst", "Pt Interior", YELLOW_C)
        b3 = create_block("Product", "O2 Bubble", GREEN_C)

        blocks = VGroup(b1, b2, b3).arrange(RIGHT, buff=1.2).move_to(ORIGIN)

        arrow1 = Arrow(b1.get_right(), b2.get_left(), buff=0.15, color=GRAY_A, stroke_width=3)
        arrow2 = Arrow(b2.get_right(), b3.get_left(), buff=0.15, color=GRAY_A, stroke_width=3)

        label1 = MathTex(r"\text{Decomposition}", font_size=16, color=GRAY_B).next_to(arrow1, UP, buff=0.1)
        label2 = MathTex(r"\text{Recoil Thrust}", font_size=16, color=GRAY_B).next_to(arrow2, UP, buff=0.1)

        # Progressive build
        self.play(FadeIn(b1, shift=RIGHT * 0.3), run_time=0.8)
        self.wait(0.5)
        self.play(GrowArrow(arrow1), FadeIn(label1), FadeIn(b2, shift=RIGHT * 0.3), run_time=1.0)
        self.wait(0.5)
        self.play(GrowArrow(arrow2), FadeIn(label2), FadeIn(b3, shift=RIGHT * 0.3), run_time=1.0)
        self.play(Indicate(b3[0], color=GREEN_A, scale_factor=1.05))
        self.wait(2.0)
```

---

## Pattern 3: Vector Field & Fluid Dynamics

```python
from manim import *
import numpy as np

class MagneticFieldAlignmentScene(Scene):
    def construct(self):
        self.camera.background_color = "#0f172a"

        # Continuous rotating magnetic field vector function
        omega = 1.0
        field = ArrowVectorField(
            lambda pos: np.array([
                -np.sin(pos[1] * 0.5),
                np.cos(pos[0] * 0.5),
                0
            ]),
            x_range=[-5.5, 5.5, 0.8],
            y_range=[-3.0, 3.0, 0.8],
            length_func=lambda norm: 0.35,
            color=BLUE_E,
        )

        # Microbot represented as oriented capsule
        bot_body = RoundedRectangle(corner_radius=0.15, height=0.4, width=1.6, color=YELLOW_C, fill_opacity=0.9)
        tip = Triangle(color=RED_C, fill_opacity=1.0).scale(0.15).rotate(-PI / 2).next_to(bot_body, RIGHT, buff=0)
        microbot = VGroup(bot_body, tip).move_to(LEFT * 3 + DOWN * 1)

        self.play(Create(field), run_time=1.5)
        self.play(FadeIn(microbot), run_time=0.8)

        # Follow curved flow path
        path = ArcBetweenPoints(LEFT * 3 + DOWN * 1, RIGHT * 3 + UP * 1, angle=-PI / 3)
        self.play(
            MoveAlongPath(microbot, path),
            Rotate(microbot, PI / 4),
            run_time=3.0,
            rate_func=linear
        )
        self.wait(2.0)
```
