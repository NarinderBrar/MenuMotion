"""Deterministic synthetic fixtures for the Phase D field templates.

Every fixture is illustrative: generated from a declared formula and seed, never
copied or digitised from a paper. ``synthetic_fixture: true`` makes renders carry a
"Synthetic fixture" caption. The real-source benchmarks (paper-014 equations, PDB
3OCR) live in ``docs/benchmarks/`` and are built by their own scripts.

Run: ``python -m scripts.phase_d_template_fixtures`` (rewrites the examples file),
then ``pnpm exec prettier --write adapters/matplotlib/examples/field_templates.json``.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any

OUTPUT = Path("adapters/matplotlib/examples/field_templates.json")


def reveal(anchor: str) -> dict[str, Any]:
    return {
        "id": "reveal",
        "kind": "reveal",
        "start": 0.08,
        "end": 0.55,
        "after": [],
        "targets": [],
        "narration_anchor": anchor,
    }


def emphasize(targets: list[str], anchor: str) -> dict[str, Any]:
    return {
        "id": "emphasize",
        "kind": "emphasize",
        "start": 0.62,
        "end": 0.9,
        "after": ["reveal"],
        "targets": targets,
        "narration_anchor": anchor,
    }


NARRATION = "The source values appear. Look at the highlighted part."


def scalar_field() -> dict[str, Any]:
    rng = random.Random(7)
    rows = []
    for j in range(12):
        for i in range(20):
            x, y = i * 0.5, j * 0.5
            bump = 3.0 * math.exp(-((x - 6.0) ** 2 + (y - 3.0) ** 2) / 2.0)
            rows.append(
                {"x": x, "y": y, "value": round(1.0 + 0.1 * x + bump + rng.gauss(0, 0.05), 6)}
            )
    return {
        "generator": "value = 1 + 0.1 x + 3 exp(-((x-6)^2+(y-3)^2)/2) + N(0, 0.05); seed 7",
        "units": {"x": "mm", "y": "mm", "value": "kPa"},
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "x": "x",
            "y": "y",
            "value": "value",
            "aspect": "equal",
            "regions": [{"id": "bump", "x0": 4.5, "x1": 7.5, "y0": 1.5, "y1": 4.5}],
            "actions": [
                reveal("The source values appear."),
                emphasize(["bump"], "Look at the highlighted part."),
            ],
        },
    }


def trajectories() -> dict[str, Any]:
    rng = random.Random(11)
    rows = []
    for track in ("A", "B", "C"):
        x, y = rng.uniform(-1, 1), rng.uniform(-1, 1)
        for step in range(31):
            rows.append({"track": track, "t": round(step * 0.1, 10), "x": x, "y": y})
            x = round(x + rng.gauss(0.03, 0.05), 6)
            y = round(y + rng.gauss(0.0, 0.05), 6)
    return {
        "generator": "Gaussian random walk, drift 0.03 m per step in x, sd 0.05 m; seed 11",
        "units": {"track": "1", "t": "s", "x": "m", "y": "m"},
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "track": "track",
            "t": "t",
            "x": "x",
            "y": "y",
            "frame_label": "laboratory x-y plane",
            "sampling_interval": 0.1,
            "actions": [
                reveal("The source values appear."),
                emphasize(["B"], "Look at the highlighted part."),
            ],
        },
    }


def mesh() -> dict[str, Any]:
    rows = []
    for j in range(4):
        for i in range(6):
            x0, y0, x1, y1 = float(i), float(j), float(i + 1), float(j + 1)
            for tri in (((x0, y0), (x1, y0), (x1, y1)), ((x0, y0), (x1, y1), (x0, y1))):
                cx = sum(p[0] for p in tri) / 3
                cy = sum(p[1] for p in tri) / 3
                rows.append(
                    {
                        "x1": tri[0][0],
                        "y1": tri[0][1],
                        "x2": tri[1][0],
                        "y2": tri[1][1],
                        "x3": tri[2][0],
                        "y3": tri[2][1],
                        "value": round(math.sin(cx / 2) * math.cos(cy / 2), 6),
                        "region": "core" if 2 <= cx <= 4 and 1 <= cy <= 3 else "shell",
                        "u": round(-(cy - 2) * 0.15, 6),
                        "v": round((cx - 3) * 0.15, 6),
                    }
                )
    return {
        "generator": "6x4 unit squares split into triangles; value = sin(cx/2) cos(cy/2); "
        "rotational u, v about (3, 2); no randomness",
        "units": {
            "x1": "mm",
            "y1": "mm",
            "x2": "mm",
            "y2": "mm",
            "x3": "mm",
            "y3": "mm",
            "value": "A/m",
            "region": "1",
            "u": "A/m",
            "v": "A/m",
        },
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "vertices": ["x1", "y1", "x2", "y2", "x3", "y3"],
            "value": "value",
            "region": "region",
            "u": "u",
            "v": "v",
            "actions": [
                reveal("The source values appear."),
                emphasize(["core"], "Look at the highlighted part."),
            ],
        },
    }


def compare() -> dict[str, Any]:
    rng = random.Random(5)
    rows = []
    for j in range(10):
        for i in range(16):
            x, y = float(i), float(j)
            base = math.exp(-((x - 8) ** 2) / 18 - ((y - 5) ** 2) / 8)
            inside = ((x - 8) / 4.5) ** 2 + ((y - 5) / 2.8) ** 2 <= 1
            rows.append(
                {
                    "x": x,
                    "y": y,
                    "left": round(base, 6),
                    "right": round(base + rng.gauss(0, 0.08), 6),
                    "mask": 1.0 if inside else 0.0,
                }
            )
    return {
        "generator": "left = Gaussian blob; right = left + N(0, 0.08); mask = ellipse; seed 5",
        "units": {"x": "px", "y": "px", "left": "a.u.", "right": "a.u.", "mask": "1"},
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "x": "x",
            "y": "y",
            "left": "left",
            "right": "right",
            "mask": "mask",
            "left_label": "Reference",
            "right_label": "Reconstruction",
            "actions": [
                reveal("The source values appear."),
                emphasize(["mask"], "Look at the highlighted part."),
            ],
        },
    }


def structure() -> dict[str, Any]:
    rows = []
    for chain, phase in (("A", 0.0), ("B", math.pi)):
        for index in range(30):
            residue = index + 1 if index < 20 else index + 4  # a numbering gap after 20
            theta = index * 100 * math.pi / 180 + phase
            rows.append(
                {
                    "chain": chain,
                    "residue": float(residue),
                    "x": round(2.3 * math.cos(theta) + (0 if chain == "A" else 12), 4),
                    "y": round(1.5 * index - 20, 4),
                    "z": round(2.3 * math.sin(theta), 4),
                }
            )
    return {
        "generator": "two ideal alpha-helix C-alpha traces (radius 2.3 Å, rise 1.5 Å, "
        "100° per residue); chain numbering gap after residue 20; no randomness",
        "units": {"chain": "1", "residue": "1", "x": "Å", "y": "Å", "z": "Å"},
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "pdb_id": "0FIX",
            "chain": "chain",
            "residue": "residue",
            "x": "x",
            "y": "y",
            "z": "z",
            "rotation_degrees": 90,
            "highlights": [{"id": "tail", "chain": "A", "start": 24, "end": 33}],
            "actions": [
                reveal("The source values appear."),
                emphasize(["tail"], "Look at the highlighted part."),
            ],
        },
    }


def ode() -> dict[str, Any]:
    return {
        "generator": "harmonic oscillator x' = y, y' = -x with a threshold reset; no data",
        "units": {},
        "rows": [],
        "params": {
            "version": "ode-trace-v1",
            "equation_id": "fixture-equation",
            "t_end": 20.0,
            "step": 0.05,
            "time_unit": "s",
            "variables": [
                {"name": "x", "unit": "m", "initial": 0.0, "rhs": [{"powers": {"y": 1}}]},
                {
                    "name": "y",
                    "unit": "m/s",
                    "initial": 1.0,
                    "rhs": [{"factor": -1, "powers": {"x": 1}}],
                },
            ],
            "parameters": [{"name": "limit", "value": 0.8}, {"name": "kick", "value": -0.3}],
            "reset": {
                "variable": "x",
                "threshold": {"params": ["limit"]},
                "add": {"x": {"params": ["kick"]}},
            },
            "actions": [
                reveal("The source values appear."),
                emphasize(["x"], "Look at the highlighted part."),
            ],
        },
    }


def volcano() -> dict[str, Any]:
    rng = random.Random(3)
    rows = []
    for index in range(600):
        effect = rng.gauss(0, 0.6) + (2.2 if index < 25 else -2.0 if index < 45 else 0.0)
        p = min(1.0, math.exp(-abs(effect) * rng.uniform(1.5, 6.0)) * rng.uniform(0.5, 1.5))
        rows.append(
            {"gene": f"G{index:03d}", "log2FC": round(effect, 6), "p_adj": float(f"{p:.6g}")}
        )
    rows[0]["p_adj"] = 0.0  # one p = 0 row exercises the declared floor
    return {
        "generator": "600 genes, 25 up- and 20 down-shifted, Gaussian effects with p = "
        "exp(-|effect| U(1.5, 6)) U(0.5, 1.5) clipped to 1; one p = 0; seed 3",
        "units": {"gene": "1", "log2FC": "log2", "p_adj": "1"},
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "x": "log2FC",
            "p": "p_adj",
            "label": "gene",
            "fc_threshold": 1.0,
            "p_threshold": 0.05,
            "p_floor": 1e-10,
            "top_labels": 4,
            "actions": [
                reveal("The source values appear."),
                emphasize(["up"], "Look at the highlighted part."),
            ],
        },
    }


def iterated_map() -> dict[str, Any]:
    item = ode()
    params = item["params"]
    params.update(
        {
            "method": "map",
            "t_end": 30.0,
            "step": 1.0,
            "time_unit": "iterations",
            "variables": [
                {
                    "name": "x",
                    "unit": "1",
                    "initial": 0.0,
                    "rhs": [{"factor": 0.5, "powers": {"x": 1}}, {"factor": 1.0}],
                }
            ],
            "parameters": [],
            "reset": None,
        }
    )
    params["actions"][1]["targets"] = ["x"]
    item["generator"] = "x_{n+1} = 0.5 x_n + 1 from x_0 = 0 (converges to 2); no data"
    return item


def stochastic() -> dict[str, Any]:
    item = ode()
    params = item["params"]
    params.update(
        {
            "method": "euler_maruyama",
            "seed": 11,
            "paths": 3,
            "t_end": 10.0,
            "step": 0.01,
            "time_unit": "s",
            "variables": [
                {
                    "name": "x",
                    "unit": "m",
                    "initial": 2.0,
                    "rhs": [{"factor": -1.0, "params": ["theta"], "powers": {"x": 1}}],
                    "noise": [{"params": ["sigma"]}],
                }
            ],
            "parameters": [{"name": "theta", "value": 0.8}, {"name": "sigma", "value": 0.5}],
            "reset": None,
        }
    )
    params["actions"][1]["targets"] = ["x"]
    item["generator"] = "Ornstein-Uhlenbeck dx = -theta x dt + sigma dW, seeds 11-13; no data"
    return item


def field_sequence() -> dict[str, Any]:
    rows = []
    for step in range(6):
        t = step * 0.5
        for j in range(10):
            for i in range(14):
                x, y = float(i), float(j)
                cx = 3 + 1.4 * step
                value = math.exp(-((x - cx) ** 2 + (y - 4.5) ** 2) / (2 + t))
                rows.append({"t": t, "x": x, "y": y, "u": round(value, 6)})
    return {
        "generator": "Gaussian pulse drifting in x and spreading over six snapshots; no randomness",
        "units": {"t": "s", "x": "um", "y": "um", "u": "a.u."},
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "x": "x",
            "y": "y",
            "value": "u",
            "time": "t",
            "aspect": "equal",
            "actions": [reveal("The source values appear.")],
        },
    }


def category_map() -> dict[str, Any]:
    classes = ("forest", "farmland", "settlement", "grassland")
    rows = []
    for j in range(12):
        for i in range(18):
            ring = math.hypot(i - 9, j - 6)
            label = classes[0] if ring < 3 else classes[3] if ring < 5 else classes[1]
            if i > 14 and j < 4:
                label = classes[2]
            rows.append({"x": float(i), "y": float(j), "land_cover": label})
    return {
        "generator": "concentric land-cover rings with a settlement corner; no randomness",
        "units": {"x": "km", "y": "km", "land_cover": "1"},
        "rows": rows,
        "params": {
            "version": "field-actions-v1",
            "dataset_id": "fixture",
            "x": "x",
            "y": "y",
            "value": "land_cover",
            "value_kind": "categorical",
            "aspect": "equal",
            "regions": [{"id": "core", "x0": 6.0, "x1": 12.0, "y0": 3.0, "y1": 9.0}],
            "actions": [
                reveal("The source values appear."),
                emphasize(["core"], "Look at the highlighted part."),
            ],
        },
    }


def compare_unmasked() -> dict[str, Any]:
    item = compare()
    for row in item["rows"]:
        del row["mask"]
    del item["units"]["mask"]
    del item["params"]["mask"]
    item["params"]["actions"] = [reveal("The source values appear.")]
    item["generator"] += "; mask column removed"
    return item


def main() -> None:
    fixtures = {
        "scalar_field_map@1": scalar_field(),
        "trajectory_playback@1": trajectories(),
        "mesh_field@1": mesh(),
        "masked_field_compare@1": compare(),
        "structure_trace@1": structure(),
        "ode_trace@1": ode(),
        "volcano_plot@1": volcano(),
    }
    fixtures["ode_trace@1"]["variants"] = {"map": iterated_map(), "sde": stochastic()}
    fixtures["scalar_field_map@1"]["variants"] = {
        "sequence": field_sequence(),
        "categorical": category_map(),
    }
    fixtures["masked_field_compare@1"]["variants"] = {"unmasked": compare_unmasked()}
    for item in fixtures.values():
        item["synthetic"] = True
        item["narration"] = NARRATION
        for variant in item.get("variants", {}).values():
            variant["synthetic"] = True
            variant["narration"] = NARRATION
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(fixtures, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
