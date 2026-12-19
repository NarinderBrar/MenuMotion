"""Local S4 acceptance experiment; no providers, remote assets, or video encoder."""

import argparse
import functools
import hashlib
import io
import json
import os
import platform
import shutil
import threading
import time
from datetime import UTC, datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
TIMES = [0, 0.25, 0.5, 1, 1.5, 2, 3, 4]
FLAGS = [
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--disable-dev-shm-usage",
    "--force-color-profile=srgb",
]


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def pixels(png):
    return Image.open(io.BytesIO(png)).convert("RGBA")


def compare(left, right):
    a, b = pixels(left), pixels(right)
    require(a.size == b.size, "Frame dimensions differ")
    diff = ImageChops.difference(a, b)
    changed = sum(any(pixel) for pixel in diff.get_flattened_data())
    return {
        "changed_pixels": changed,
        "max_channel_delta": max(high for _low, high in diff.getextrema()),
    }


def capture(page, t, destination):
    started = time.perf_counter()
    page.evaluate("t => window.__seek(t)", t)
    rendered = time.perf_counter()
    png = page.locator("canvas").screenshot(timeout=15000)
    finished = time.perf_counter()
    image = pixels(png)
    colors = image.convert("RGB").getcolors(image.width * image.height)
    require(colors is not None and len(colors) > 16, "Blank or nearly blank capture")
    destination.write_bytes(png)
    return png, {
        "time": t,
        "file": str(destination.relative_to(ROOT)),
        "rgba_sha256": hashlib.sha256(image.tobytes()).hexdigest(),
        "seek_render_ms": (rendered - started) * 1000,
        "seek_capture_ms": (finished - started) * 1000,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--chromium", default=shutil.which("google-chrome") or shutil.which("chromium")
    )
    args = parser.parse_args()
    require(args.chromium, "Install local Chromium or pass --chromium /path/to/browser")
    require(
        (ROOT / "node_modules/three/build/three.module.js").exists(), "Run npm ci in spike first"
    )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    output = ROOT / "artifacts" / stamp
    output.mkdir(parents=True)
    result = {
        "timestamp": stamp,
        "status": "failed",
        "system": {"platform": platform.platform(), "machine": platform.machine()},
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
        "dependencies": {name: version(name) for name in ("playwright", "pillow")},
        "browser_path": args.chromium,
        "flags": FLAGS,
        "tolerance": {"changed_pixels": 0, "max_channel_delta": 0},
        "resolution": [640, 360],
        "thumbnail_resolution": [320, 180],
        "seed": 42,
        "times": TIMES,
        "runs": [],
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(ROOT)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    baseline = {}
    baseline_thumbnails = {}
    try:
        with sync_playwright() as playwright:
            for run_index in range(2):
                started = time.perf_counter()
                browser = playwright.chromium.launch(
                    executable_path=args.chromium, headless=True, args=FLAGS
                )
                run = {
                    "browser_version": browser.version,
                    "launch_ms": (time.perf_counter() - started) * 1000,
                    "frames": [],
                    "thumbnails": [],
                }
                result["runs"].append(run)
                try:
                    context = browser.new_context(
                        viewport={"width": 640, "height": 360}, device_scale_factor=1
                    )
                    # Only local assets are allowed, including all Three.js module imports.
                    context.route(
                        "**/*",
                        lambda route: route.continue_()
                        if route.request.url.startswith(origin + "/")
                        else route.abort(),
                    )
                    errors = []

                    def collect_errors(page, collected=errors):
                        page.on("pageerror", lambda error: collected.append(str(error)))

                    context.on("page", collect_errors)
                    page = context.new_page()
                    loaded = time.perf_counter()
                    page.goto(origin + "/index.html?seed=42")
                    page.wait_for_function("window.__ready === true")
                    run["page_ready_ms"] = (time.perf_counter() - loaded) * 1000
                    run["webgl"] = page.evaluate("window.__captureInfo")
                    require("SwiftShader" in run["webgl"]["renderer"], "CPU renderer not confirmed")
                    frames = {}
                    for index, t in enumerate(TIMES):
                        png, record = capture(page, t, output / f"run{run_index}-frame{index}.png")
                        if run_index == 0:
                            baseline[t] = png
                        record["comparison"] = compare(baseline[t], png)
                        require(
                            record["comparison"]["changed_pixels"] == 0, f"Frame differs at {t}"
                        )
                        frames[t] = png
                        run["frames"].append(record)
                    require(
                        compare(frames[0], frames[1.5])["changed_pixels"] > 0,
                        "Time does not change image",
                    )
                    for index, t in enumerate([1.5, 4, 0, 1.5]):
                        png, _ = capture(page, t, output / f"run{run_index}-seek{index}.png")
                        require(
                            compare(frames[t], png)["changed_pixels"] == 0,
                            "Seek depends on history",
                        )
                    run["out_of_order_seek_passed"] = True
                    page.goto(origin + "/index.html?seed=43")
                    page.wait_for_function("window.__ready === true")
                    png, _ = capture(page, 0, output / f"run{run_index}-seed43.png")
                    run["seed_control"] = compare(frames[0], png)
                    require(run["seed_control"]["changed_pixels"] > 0, "Seed does not change image")
                    for chapter in page.evaluate("window.__chapters"):
                        thumb = context.new_page()
                        began = time.perf_counter()
                        thumb.goto(origin + "/index.html?seed=42&width=320&height=180")
                        thumb.wait_for_function("window.__ready === true")
                        png, record = capture(
                            thumb, chapter["time"], output / f"run{run_index}-{chapter['id']}.png"
                        )
                        record["page_ready_and_capture_ms"] = (time.perf_counter() - began) * 1000
                        record["chapter"] = chapter["id"]
                        if run_index == 0:
                            baseline_thumbnails[chapter["id"]] = png
                        record["comparison"] = compare(baseline_thumbnails[chapter["id"]], png)
                        require(record["comparison"]["changed_pixels"] == 0, "Thumbnail differs")
                        run["thumbnails"].append(record)
                        thumb.close()
                    require(not errors, f"Browser errors: {errors}")
                    run["time_control"] = compare(frames[0], frames[1.5])
                finally:
                    browser.close()
        result["status"] = "passed"
    except Exception as error:
        result["error"] = str(error)
        raise
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        results = ROOT / "results"
        results.mkdir(exist_ok=True)
        report = results / f"{stamp}.json"
        report.write_text(json.dumps(result, indent=2) + "\n")
        print(report)
        print(f"S4 {result['status']}")


if __name__ == "__main__":
    main()
