"""Render the Phase D field templates through the real Matplotlib adapter.

Runs validate -> plan -> render -> verify for every synthetic fixture and the two
real-source benchmarks (paper-014 equations, PDB 3OCR) at still, preview and
final tiers, then writes contact sheets and a JSON report. It needs the pinned
Matplotlib runtime, so run it inside the sandbox image, e.g.::

    docker run --rm -v "$PWD:/work" -w /work --entrypoint python menumotion-matplotlib:local \\
        -m scripts.check_field_templates --output .cache/phase-d/field-templates

No queue, database or model call is involved; this checks adapter behaviour only.
"""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
from pathlib import Path
from typing import Any, Literal

from menumotion_agent.adapters.layout import tier_settings
from menumotion_agent.adapters.matplotlib_adapter import MatplotlibAdapter
from menumotion_agent.adapters.reference import digest
from menumotion_api.results.build import build_result
from menumotion_api.results.npz import read_result, write_result
from PIL import Image

from menumotion_specs.models import ArtifactRef, DatasetAnchor, DatasetEvidence, RenderSpec, Timing

Quality = Literal["still", "preview", "final"]
CLIP_FRAMES = {"still": 1, "preview": 36, "final": 36}


def dataset_bytes(rows: list[dict[str, Any]], units: dict[str, str], synthetic: bool) -> bytes:
    dataset = DatasetEvidence(
        id="fixture",
        description="Phase D template source",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash="sha256:" + "c" * 64, columns=list(rows[0])),
        units=units,
    )
    metadata, columns = read_result(
        build_result(dataset, [{k: str(v) for k, v in row.items()} for row in rows])
    )
    if synthetic:
        metadata["synthetic_fixture"] = True
    return write_result(metadata, columns)


def cases() -> list[dict[str, Any]]:
    examples = json.loads(Path("adapters/matplotlib/examples/field_templates.json").read_text())
    result = []
    for template, item in examples.items():
        if template == "ode_trace@1":
            raw = b"x' = y; y' = -x; reset x -> x + kick at x = limit (synthetic fixture)"
            result.append(
                {
                    "name": "fixture-ode",
                    "template": template,
                    "params": item["params"],
                    "input": ("equation", raw),
                }
            )
        else:
            raw = dataset_bytes(item["rows"], item["units"], synthetic=True)
            result.append(
                {
                    "name": f"fixture-{template.split('@')[0]}",
                    "template": template,
                    "params": item["params"],
                    "input": ("results", raw),
                }
            )
        for variant, extra in item.get("variants", {}).items():
            if template == "ode_trace@1":
                result.append(
                    {
                        "name": f"fixture-ode-{variant}",
                        "template": template,
                        "params": extra["params"],
                        "input": ("equation", extra["generator"].encode()),
                    }
                )
                continue
            raw = dataset_bytes(extra["rows"], extra["units"], synthetic=True)
            result.append(
                {
                    "name": f"fixture-{template.split('@')[0]}-{variant}",
                    "template": template,
                    "params": extra["params"],
                    "input": ("results", raw),
                }
            )
    # Every real-source benchmark file for these templates.
    templates = set(examples)
    for path in sorted(Path("docs/benchmarks").glob("Phase_D_*_v1.json")):
        bench = json.loads(path.read_text())
        if bench.get("template") not in templates:
            continue
        name = "benchmark-" + str(bench["benchmark_id"]).removeprefix("Phase_D_").removesuffix(
            "_v1"
        )
        if bench["template"] == "ode_trace@1":
            binding = bench["source_binding"]
            text = str(binding.get("equations") or binding.get("update_rule") or path.name)
            result.append(
                {
                    "name": name,
                    "template": bench["template"],
                    "params": bench["params"],
                    "input": ("equation", text.encode()),
                }
            )
            continue
        with Path(bench["dataset"]["csv"]).open(newline="") as handle:
            rows = [dict(row) for row in csv.DictReader(handle)]
        raw = dataset_bytes(rows, bench["dataset"]["units"], synthetic=False)
        result.append(
            {
                "name": name,
                "template": bench["template"],
                "params": bench["params"],
                "input": ("results", raw),
            }
        )
    return result


def render(case: dict[str, Any], quality: Quality, out: Path) -> dict[str, Any]:
    adapter = MatplotlibAdapter()
    tier = tier_settings(quality)
    name, raw = case["input"]
    spec = RenderSpec(
        adapter="matplotlib",
        adapter_version=adapter.version,
        template=case["template"],
        params=case["params"],
        inputs=[ArtifactRef(name=name, sha256=digest(raw))],
        quality=quality,
        resolution=list(tier.resolution),
        timing=Timing(fps=tier.fps, frames=CLIP_FRAMES[quality]),
        alpha=False,
        seed=42,
    )
    issues = adapter.validate(spec)
    if issues:
        return {"quality": quality, "passed": False, "error": issues[0].message}
    frames: list[Path] = []
    checks: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        inputs = Path(tmp)
        (inputs / name).write_bytes(raw)
        for chunk in adapter.plan(spec):
            target = out / quality
            result = adapter.render(chunk, inputs, target, lambda _: None)
            for check in adapter.verify(result, spec):
                checks.append({"code": check.code, "passed": check.passed})
            frames += [target / item.path for item in result.files]
    return {
        "quality": quality,
        "passed": bool(checks) and all(c["passed"] for c in checks),
        "checks": checks,
        "frames": [str(p) for p in frames],
        "resolution": list(tier.resolution),
    }


def sheet(frames: list[str], path: Path) -> None:
    picks = [
        frames[i] for i in sorted({0, len(frames) // 3, 2 * len(frames) // 3, len(frames) - 1})
    ]
    images = [Image.open(p).convert("RGB") for p in picks]
    width = sum(i.width for i in images) // 2
    height = max(i.height for i in images) // 2
    canvas = Image.new("RGB", (width, height), "white")
    x = 0
    for image in images:
        small = image.resize((image.width // 2, image.height // 2))
        canvas.paste(small, (x, 0))
        x += small.width
    canvas.save(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".cache/phase-d/field-templates"))
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    report = []
    for case in cases():
        if args.only and args.only not in case["name"]:
            continue
        out = args.output / case["name"]
        entry: dict[str, Any] = {"name": case["name"], "template": case["template"], "runs": []}
        for quality in ("still", "preview", "final"):
            try:
                run = render(case, quality, out)
            except Exception as error:  # report every failure with its reason
                run = {
                    "quality": quality,
                    "passed": False,
                    "error": f"{type(error).__name__}: {error}",
                }
            if run.get("frames") and quality != "still":
                sheet(run["frames"], out / f"{quality}-sheet.png")
            run.pop("frames", None)
            entry["runs"].append(run)
            print(
                case["name"],
                quality,
                "PASS" if run["passed"] else f"FAIL {run.get('error', run.get('checks'))}",
            )
        report.append(entry)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "report.json").write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
