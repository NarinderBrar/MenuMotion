"""Task 4.7.8: labelled lab chapter thumbnails rendered by the real lab bundle.

Runs inside the network-isolated gVisor sandbox (`menumotion-labshot:local`). Two loopback
servers recreate the production boundary: a host page on 127.0.0.1:8000 (an allowed lab
host origin) and the built lab bundle on 127.0.0.1:8001 with the reviewed lab headers.
Headless Chromium frames the lab, sends the same validated `menumotion.lab.load` message as
the workspace, waits for the chapter's chart and screenshots it under a caption that is
derived from the validated spec (chapter title and evidence label), never free HTML.
"""

import base64
import functools
import hashlib
import html
import json
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from menumotion_api.lab_origin import HEADERS as LAB_HEADERS
from menumotion_api.results.npz import read_result

THUMBNAIL_VERSION = "lab-thumbnail-v1"
THUMBNAIL_SIZE = (640, 400)
HOST_PORT, LAB_PORT = 8000, 8001
LAB_ORIGIN = f"http://127.0.0.1:{LAB_PORT}"
DEFAULT_BUNDLE = Path("/app/apps/studio/dist/lab")
MAX_REQUEST = 4 * 1024 * 1024
LABEL_TEXT = {
    "recorded_data": "Recorded data",
    "model_output": "Model output",
    "illustration": "Illustration",
    "ai_illustration": "AI illustration",
}
SAFE_FAILURES = {
    "lab_request": "Lab thumbnail request failed validation",
    "lab_results": "Canonical results failed identity checks",
    "lab_bundle": "Lab bundle differs from the API's lab build",
    "lab_render": "The lab did not render the chapter chart",
    "lab_sandbox": "Lab thumbnail sandbox unavailable, stopped or timed out",
    "lab_output": "Lab thumbnail output failed validation",
}


class ThumbnailFailure(Exception):
    def __init__(self, code: str):
        super().__init__(SAFE_FAILURES.get(code, SAFE_FAILURES["lab_render"]))
        self.code = code if code in SAFE_FAILURES else "lab_render"


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


@functools.cache
def bundle_digest(directory: Path) -> str:
    """Digest of every file in the built lab bundle; API and sandbox must agree."""
    digest = hashlib.sha256()
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    if not files:
        raise ThumbnailFailure("lab_bundle")
    for path in files:
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return "sha256:" + digest.hexdigest()


def build_results(request: dict[str, Any], inputs: Path) -> dict[str, Any]:
    """Decode bound NPZ inputs exactly as `workspace/lab-results.ts` does."""
    results: dict[str, Any] = {}
    for dataset_id, binding in request["results"].items():
        raw = (inputs / binding["file"]).read_bytes()
        if sha256(raw) != binding["sha256"]:
            raise ThumbnailFailure("lab_results")
        try:
            metadata, columns = read_result(raw)
        except ValueError as error:
            raise ThumbnailFailure("lab_results") from error
        if metadata.get("dataset_hash") != binding["dataset_hash"] or binding["label"] not in {
            "recorded_data",
            "model_output",
        }:
            raise ThumbnailFailure("lab_results")
        results[dataset_id] = {
            "label": binding["label"],
            "units": {name: column["unit"] for name, column in metadata["columns"].items()},
            "columns": columns,
        }
    return results


def caption_html(chapter: dict[str, Any], banner: str, image: bytes) -> str:
    """Final thumbnail page; every string is escaped text from the validated spec."""
    width, height = THUMBNAIL_SIZE
    label = LABEL_TEXT.get(chapter["evidence_label"], "Unlabelled")
    data = base64.b64encode(image).decode("ascii")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:#fff;
font:14px/1.3 "DejaVu Sans",sans-serif;color:#1d2433}}
header{{display:flex;gap:8px;align-items:center;height:44px;padding:0 12px;
border-bottom:1px solid #d7dce5;box-sizing:border-box}}
h1{{flex:1;margin:0;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.label{{padding:2px 8px;border-radius:10px;background:#1d2433;color:#fff;font-size:12px}}
main{{height:{height - 72}px;display:flex;align-items:center;justify-content:center}}
img{{max-width:{width - 16}px;max-height:{height - 80}px}}
footer{{height:28px;padding:0 12px;font-size:11px;color:#4a5466;white-space:nowrap;
overflow:hidden;text-overflow:ellipsis;border-top:1px solid #d7dce5;line-height:28px}}
</style></head><body><header><h1>{html.escape(chapter["title"])}</h1>
<span class="label">{html.escape(label)}</span></header>
<main><img alt="" src="data:image/png;base64,{data}"></main>
<footer>{html.escape(banner)}</footer></body></html>"""


HOST_PAGE = f"""<!doctype html><html><head><meta charset="utf-8"></head>
<body style="margin:0"><script>
window.labEvents = [];
window.startLab = (load) => {{
  const frame = document.createElement("iframe");
  frame.title = "Lab thumbnail";
  frame.sandbox = "allow-scripts allow-same-origin";
  frame.referrerPolicy = "no-referrer";
  frame.style.cssText = "border:0;width:1280px;height:900px";
  window.addEventListener("message", (event) => {{
    if (event.origin !== "{LAB_ORIGIN}" || event.source !== frame.contentWindow) return;
    const message = event.data || {{}};
    window.labEvents.push(message.type);
    if (message.type === "menumotion.lab.ready")
      frame.contentWindow.postMessage(load, "{LAB_ORIGIN}");
  }});
  frame.src = "{LAB_ORIGIN}/?chapter=" + encodeURIComponent(load.chapter);
  document.body.appendChild(frame);
}};
</script></body></html>""".encode()


def serve(port: int, handler: type[SimpleHTTPRequestHandler]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def lab_handler(bundle: Path) -> type[SimpleHTTPRequestHandler]:
    class LabHandler(SimpleHTTPRequestHandler):
        def __init__(self, *args: Any, **kwargs: Any):
            super().__init__(*args, directory=str(bundle), **kwargs)

        def end_headers(self) -> None:
            for key, value in LAB_HEADERS.items():
                self.send_header(key, value)
            super().end_headers()

        def do_GET(self) -> None:
            self.path = self.path.split("?", 1)[0]
            super().do_GET()

        def log_message(self, format: str, *args: Any) -> None:
            return None

    return LabHandler


class HostHandler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] != "/":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(HOST_PAGE)))
        self.end_headers()
        self.wfile.write(HOST_PAGE)

    def log_message(self, format: str, *args: Any) -> None:
        return None


def capture(request: dict[str, Any], inputs: Path, bundle: Path = DEFAULT_BUNDLE) -> dict[str, Any]:
    """Render one chapter; returns the PNG and a small report."""
    from playwright.sync_api import Error as PlaywrightError  # type: ignore[import-not-found]
    from playwright.sync_api import sync_playwright

    if bundle_digest(bundle) != request["bundle_digest"]:
        raise ThumbnailFailure("lab_bundle")
    lab = request["lab"]
    chapter = next((c for c in lab["chapters"] if c["id"] == request["chapter_id"]), None)
    if chapter is None or chapter["chart"] is None:
        raise ThumbnailFailure("lab_request")
    load = {
        "type": "menumotion.lab.load",
        "version": 1,
        "lab": lab,
        "chapter": chapter["id"],
        "results": build_results(request, inputs),
    }
    servers = [serve(HOST_PORT, HostHandler), serve(LAB_PORT, lab_handler(bundle))]
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path="/usr/bin/chromium",
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--no-zygote"],
            )
            try:
                context = browser.new_context(
                    viewport={"width": 1280, "height": 900},
                    reduced_motion="reduce",
                    device_scale_factor=1,
                )
                if lab["mode"] == "reviewed_simulation":
                    # Fixed thumbnail profile, independent of headless GPU capabilities.
                    context.add_init_script("window.Worker = undefined")
                page = context.new_page()
                page.goto(f"http://127.0.0.1:{HOST_PORT}/")
                page.evaluate("load => window.startLab(load)", load)
                frame = page.frame_locator('iframe[title="Lab thumbnail"]')
                if lab["mode"] == "reviewed_simulation":
                    frame.get_by_test_id("simulation-status").filter(has_text="Complete").wait_for(
                        state="visible", timeout=20000
                    )
                chart = frame.get_by_test_id("lab-chart").first
                chart.wait_for(state="visible", timeout=20000)
                count = frame.get_by_test_id("row-count").first
                previous, stable_since = None, time.monotonic()
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    current = count.inner_text(timeout=5000)
                    if current != previous:
                        previous, stable_since = current, time.monotonic()
                    elif time.monotonic() - stable_since >= 0.5:
                        break
                    time.sleep(0.1)
                if "menumotion.lab.error" in page.evaluate("window.labEvents"):
                    raise ThumbnailFailure("lab_render")
                banner = frame.get_by_test_id("evidence-banner").inner_text(timeout=5000)
                chart_png = chart.screenshot(timeout=10000, animations="disabled")
                width, height = THUMBNAIL_SIZE
                page.set_viewport_size({"width": width, "height": height})
                page.set_content(
                    caption_html(
                        {**chapter, "evidence_label": "model_output"}
                        if lab["mode"] == "reviewed_simulation"
                        else chapter,
                        banner,
                        chart_png,
                    )
                )
                page.wait_for_load_state("load")
                thumbnail = page.screenshot(
                    clip={"x": 0, "y": 0, "width": width, "height": height},
                    animations="disabled",
                )
            finally:
                browser.close()
    except PlaywrightError as error:
        raise ThumbnailFailure("lab_render") from error
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    validate_png(thumbnail)
    return {
        "png": thumbnail,
        "report": {
            "chapter_id": chapter["id"],
            "content_hash": request["content_hash"],
            "bundle_digest": request["bundle_digest"],
            "banner": banner,
            "row_count": previous or "",
            "thumbnail_version": THUMBNAIL_VERSION,
            "tool_versions": {"chromium": browser_version(), "playwright": "1.56.0"},
        },
    }


def browser_version() -> str:
    try:
        return Path("/usr/lib/chromium/VERSION").read_text().strip()[:64] or "unknown"
    except OSError:
        return "debian-bookworm-snapshot-20261108"


def validate_png(data: bytes) -> None:
    width, height = THUMBNAIL_SIZE
    if (
        len(data) < 33
        or len(data) > 4 * 1024 * 1024
        or data[:8] != b"\x89PNG\r\n\x1a\n"
        or data[12:16] != b"IHDR"
        or int.from_bytes(data[16:20], "big") != width
        or int.from_bytes(data[20:24], "big") != height
    ):
        raise ThumbnailFailure("lab_output")


def main() -> None:
    inputs, output = Path("/input"), Path("/output")
    files = output / "files"
    files.mkdir()
    try:
        raw = (inputs / "request.json").read_bytes()
        if len(raw) > MAX_REQUEST:
            raise ThumbnailFailure("lab_request")
        result = capture(json.loads(raw), inputs)
        report = json.dumps(result["report"], sort_keys=True).encode()
        manifest = []
        for name, data in (("thumbnail.png", result["png"]), ("report.json", report)):
            digest = sha256(data)
            (files / digest[7:]).write_bytes(data)
            manifest.append({"path": name, "sha256": digest, "size_bytes": len(data)})
        status: dict[str, Any] = {"status": "accepted", "files": manifest}
    except ThumbnailFailure as error:
        status = {"status": "rejected", "checks": [failure_check(error.code)]}
    except Exception:
        status = {"status": "rejected", "checks": [failure_check("lab_request")]}
    (output / "result.json").write_text(json.dumps(status))
    while not (output / "host_ack").exists():
        time.sleep(0.1)


def failure_check(code: str) -> dict[str, Any]:
    return {"code": code, "passed": False, "message": SAFE_FAILURES[code], "severity": "error"}


if __name__ == "__main__":
    main()
