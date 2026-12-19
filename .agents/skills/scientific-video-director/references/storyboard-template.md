# Canonical Scientific Storyboard Template

This template demonstrates a complete, production-grade scientific storyboard for a 90-second research video on micro-robotics (*"Magnetic Control of Tubular Catalytic Microbots"*).

---

## Storyboard Overview

- **Total Duration**: 90 seconds (14 scenes)
- **Primary Object**: Tubular catalytic micro-motor (10 µm length, 2 µm diameter)
- **Adapters Used**: Blender (5 scenes), Manim (6 scenes), Matplotlib (3 scenes)

---

## Scene-by-Scene Breakdown

### Scene 01: The Microscopic Anomaly (Hook)
- **Time**: 0.0s – 4.0s (4.0s)
- **Story Stage**: `hook`
- **Adapter**: `blender` (`hero_object_closeup@1`)
- **Evidence**: `fig-1b`, `sec-1`
- **Visual**: Extreme macro push-in on a metallic tubular structure suspended in fluid. Suddenly, periodic micro-bubbles emerge from one opening, propelling the cylinder forward across the frame.
- **Camera**: Macro tracking pan, shallow depth of field.
- **Narration**: "At the microscale, navigating viscous fluids is like swimming through thick honey."
- **Status Label**: `illustration`

### Scene 02: The Hydrodynamic Bottleneck (Problem)
- **Time**: 4.0s – 10.0s (6.0s)
- **Story Stage**: `problem`
- **Adapter**: `manim` (`flow_chain@1`)
- **Evidence**: `sec-1`, `fig-2`
- **Visual**: 2D comparison between low Reynolds number viscous drag versus catalytic bubble thrust vectors. Arrows illustrate symmetric vs asymmetric fluid displacement.
- **Camera**: Static 2D orthographic canvas.
- **Narration**: "Traditional microbots struggle with directional control because low Reynolds numbers render reciprocal motion completely ineffective."
- **Status Label**: `model_output`

### Scene 03: Tubular Architecture & Catalytic Layer (Mechanism Step 1)
- **Time**: 10.0s – 18.0s (8.0s)
- **Story Stage**: `mechanism`
- **Adapter**: `blender` (`hero_object_closeup@1`)
- **Evidence**: `fig-1a`, `fig-1c`
- **Visual**: 45-degree orbital cutaway view revealing the inner platinum catalyst layer, middle ferromagnetic nickel alignment band, and outer biocompatible polymer shell.
- **Camera**: Slow orbit (30 degrees), smooth rim lighting.
- **Narration**: "The solution is a multi-layered rolled microtubule: an inner platinum catalyst layer decomposes hydrogen peroxide into oxygen bubbles, while an embedded nickel shell enables magnetic torque alignment."
- **Status Label**: `model_output`

### Scene 04: Catalytic Reaction & Equation Build (Mechanism Step 2)
- **Time**: 18.0s – 25.0s (7.0s)
- **Story Stage**: `mechanism`
- **Adapter**: `manim` (`equation_build@1`)
- **Evidence**: `eq-1`, `sec-2-2`
- **Visual**: Step-by-step assembly of the chemical decomposition rate equation:
  $$2\,\text{H}_2\text{O}_2 \xrightarrow{\text{Pt}} 2\,\text{H}_2\text{O} + \text{O}_2 \uparrow$$
  Highlighting rate coefficients and bubble nucleation frequency.
- **Camera**: Centered static canvas with highlight boxes.
- **Narration**: "Catalytic decomposition generates oxygen micro-cavities that expand and detach with millisecond regularity, producing steady recoil propulsion."
- **Status Label**: `model_output`

### Scene 05: External Magnetic Steering (Mechanism Step 3)
- **Time**: 25.0s – 33.0s (8.0s)
- **Story Stage**: `mechanism`
- **Adapter**: `blender` (`hero_object_closeup@1`)
- **Evidence**: `fig-3`, `sec-3`
- **Visual**: Wide field showing three external Helmholtz coil pairs generating a 3D rotating vector field. As the field vector rotates, the microbot turns smoothly in real time.
- **Camera**: High-angle isometric view with animated magnetic flux lines.
- **Narration**: "Three-axis magnetic coils apply remote rotational torques, steering the microbot in any direction without restricting bubble expulsion."
- **Status Label**: `model_output`

### Scene 06: Controlled Trajectory Tracking (Experimental Evidence)
- **Time**: 33.0s – 42.0s (9.0s)
- **Story Stage**: `evidence`
- **Adapter**: `manim` (`figure_callout@1`)
- **Evidence**: `fig-4a`, `fig-4b`
- **Visual**: High-resolution optical microscopy frame of microbot tracing an intentional 'S' pattern in microchannels, with zoomed callout showing real bubble ejection frequency.
- **Camera**: Smooth zoom into callout window on right third of frame.
- **Narration**: "In experiments, microbots achieved steering precision under five micrometers while tracing complex prescribed paths across fluidic channels."
- **Status Label**: `recorded_data`

### Scene 07: Velocity vs. Peroxide Concentration (Results)
- **Time**: 42.0s – 52.0s (10.0s)
- **Story Stage**: `results`
- **Adapter**: `matplotlib` (`line_reveal@1`)
- **Evidence**: `fig-5`, `table-1`
- **Visual**: Quantitative plot of swimming velocity ($\mu\text{m/s}$) against $\text{H}_2\text{O}_2$ fuel concentration (0% to 5%). Data points with standard deviation bars reveal progressively left-to-right, followed by linear fit curve.
- **Camera**: Clear 2D coordinate view with labeled units and zero baseline.
- **Narration**: "Swimming speeds scaled linearly with fuel concentration, reaching velocities exceeding two hundred micrometers per second at three percent peroxide."
- **Status Label**: `recorded_data`

### Scene 08: Key Takeaway & Biomedical Horizon (Conclusion)
- **Time**: 52.0s – 60.0s (8.0s)
- **Story Stage**: `conclusion`
- **Adapter**: `manim` (`stage_sequence@1`)
- **Evidence**: `sec-5`
- **Visual**: 3-stage sequence summarizing propulsion, precision magnetic guidance, and future targeted drug-delivery cargo release.
- **Camera**: Wide 2D hold with distinct summary cards.
- **Narration**: "By decoupling chemical propulsion from remote magnetic steering, tubular microbots establish a robust platform for future targeted microscale delivery."
- **Status Label**: `model_output`
