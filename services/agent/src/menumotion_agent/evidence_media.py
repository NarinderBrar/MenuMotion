"""Bounded figure crops and selected PDF page rasters inside the offline gVisor image."""

import hashlib
import importlib
import json
import math
import re
import stat
import subprocess
import time
import warnings
from pathlib import Path
from typing import Any

LIMIT = 32 * 1024 * 1024


def algorithm_hash() -> str:
    return "sha256:" + hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def prepare(root: Path, output: Path, request: dict[str, Any]) -> dict[str, Any]:
    selections = request["selections"]
    if not isinstance(selections, list) or not 1 <= len(selections) <= 4:
        raise ValueError("Select one to four images/pages")
    pil: Any = importlib.import_module("PIL.Image")
    pil.MAX_IMAGE_PIXELS = 16000000
    warnings.simplefilter("error", pil.DecompressionBombWarning)
    files = output / "files"
    files.mkdir()
    prepared = []
    for index, item in enumerate(selections):
        sha = item["sha256"]
        if not isinstance(sha, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", sha) is None:
            raise ValueError("Invalid source hash")
        path = root / sha[7:]
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
            raise ValueError("Media source must be a bounded regular file")
        if "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError("Source hash differs")
        box = item.get("box", [0.0, 0.0, 1.0, 1.0])
        if (
            not isinstance(box, list)
            or len(box) != 4
            or any(type(value) not in {int, float} or not math.isfinite(value) for value in box)
            or not 0 <= box[0] < box[2] <= 1
            or not 0 <= box[1] < box[3] <= 1
        ):
            raise ValueError("Crop must use ordered normalized coordinates")
        kind = item["kind"]
        if kind == "page":
            page = item.get("page")
            if type(page) is not int or not 1 <= page <= 100:
                raise ValueError("PDF page must be 1–100")
            metadata = subprocess.run(
                ["pdfinfo", str(path)], capture_output=True, text=True, check=True, timeout=10
            ).stdout
            pages = int(
                next(
                    line.partition(":")[2]
                    for line in metadata.splitlines()
                    if line.startswith("Pages:")
                )
            )
            if page > pages or pages > 100:
                raise ValueError("Page is outside the accepted PDF limit")
            prefix = Path("/tmp") / f"evidence-page-{index}"
            subprocess.run(
                [
                    "pdftoppm",
                    "-f",
                    str(page),
                    "-l",
                    str(page),
                    "-scale-to",
                    "1280",
                    "-singlefile",
                    "-png",
                    str(path),
                    str(prefix),
                ],
                check=True,
                capture_output=True,
                timeout=30,
            )
            path = prefix.with_suffix(".png")
        elif kind != "figure":
            raise ValueError("Unsupported media selection")
        with pil.open(path) as image:
            if image.format not in {"PNG", "JPEG"}:
                raise ValueError("Only PNG/JPEG figures are supported")
            width, height = image.size
            if max(width, height) > 8192 or width * height > 16000000:
                raise ValueError("Figure exceeds pixel limits")
            image.load()
            pixels = [
                math.floor(box[0] * width),
                math.floor(box[1] * height),
                math.ceil(box[2] * width),
                math.ceil(box[3] * height),
            ]
            cropped = image.convert("RGB").crop(pixels)
            cropped.thumbnail((1280, 1280), pil.Resampling.LANCZOS)
            temporary = Path("/tmp") / f"evidence-crop-{index}.png"
            cropped.info.clear()
            cropped.save(temporary, format="PNG", optimize=False)
            content = temporary.read_bytes()
            if len(content) > 8 * 1024 * 1024:
                raise ValueError("Prepared image exceeds output limit")
            digest = hashlib.sha256(content).hexdigest()
            (files / digest).write_bytes(content)
            prepared.append(
                {
                    "source_sha256": sha,
                    "kind": kind,
                    "page": item.get("page"),
                    "box": box,
                    "pixel_box": pixels,
                    "source_dimensions": [width, height],
                    "dimensions": list(cropped.size),
                    "sha256": "sha256:" + digest,
                    "size_bytes": len(content),
                    "path": f"prepared-{index}.png",
                }
            )
    return {
        "version": "evidence-media-v1",
        "algorithm_hash": algorithm_hash(),
        "pillow": pil.__version__,
        "prepared": prepared,
    }


def main() -> None:
    output = Path("/output")
    try:
        report = prepare(
            Path("/input"), output, json.loads(Path("/input/request.json").read_text())
        )
        body = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        sha = hashlib.sha256(body).hexdigest()
        (output / "files" / sha).write_bytes(body)
        result: dict[str, Any] = {
            "status": "accepted",
            "files": [
                {key: item[key] for key in ("sha256", "size_bytes", "path")}
                for item in report["prepared"]
            ]
            + [{"sha256": "sha256:" + sha, "size_bytes": len(body), "path": "media-report.json"}],
        }
        result["files"] = list({item["sha256"]: item for item in result["files"]}.values())
    except Exception as error:
        result = {"status": "rejected", "error_type": type(error).__name__}
    (output / "result.json").write_text(json.dumps(result))
    deadline = time.monotonic() + 30
    while not (output / "host_ack").exists() and time.monotonic() < deadline:
        time.sleep(0.1)


if __name__ == "__main__":
    main()
