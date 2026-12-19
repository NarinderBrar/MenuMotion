"""Headless control check for one generated_module lab (no model calls).

Serves the built lab bundle through the real ``lab_origin`` app (its CSP and CORS
headers), loads the lab the way Studio does, then drives every control the module
declares in ``controls()`` by keyboard and pointer, found by its accessible label.
Every state the frame reports is compared with the Python expression evaluator.

    python -m scripts.check_generated_lab --lab lab.json --report report.json

Needs Playwright (``uv run --with playwright==1.56.0``), Chrome/Chromium and
``make lab-build``. When any is missing the report says ``skipped`` with a reason.
"""

import argparse
import importlib
import json
import math
import shutil
import socket
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from PIL import Image

from menumotion_specs.models import LabSpec

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "apps/studio/dist/lab"
DEFAULT_HOST_ORIGIN = "http://127.0.0.1:8000"
READY_SECONDS = 30  # software WebGL (swiftshader) is slow to start
STATE_SECONDS = 3
MIN_DRAWN_FRACTION = 0.01
RECORDER = """window.genlab = { ready: null, states: [], error: null };
window.addEventListener("message", event => {
  const message = event.data || {};
  if (message.type === "menumotion.genlab.ready") window.genlab.ready = message;
  if (message.type === "menumotion.genlab.state") window.genlab.states.push(message);
  if (message.type === "menumotion.genlab.error") window.genlab.error = message;
});"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def close(left: float, right: float) -> bool:
    return math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-12)


def drawn_fraction(image: Image.Image, margin: int = 4, threshold: int = 16) -> float:
    """Share of pixels clearly unlike the dominant (background) colour.

    Edges are trimmed first: a one-pixel bright frame edge alone gave a blank canvas a
    standard deviation of ~12, so a plain stddev check passed modules that never drew.
    """
    width, height = image.size
    inner = image.crop(
        (margin, margin, max(margin + 1, width - margin), max(margin + 1, height - margin))
    )
    pixels = list(inner.getdata())
    background = Counter(pixels).most_common(1)[0][0]
    drawn = sum(
        1
        for pixel in pixels
        if max(abs(a - b) for a, b in zip(pixel, background, strict=True)) > threshold
    )
    return drawn / len(pixels)


def host_page(lab_url: str, load: dict[str, Any]) -> bytes:
    page = """<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0">
<iframe id="lab" title="Lab" sandbox="allow-scripts allow-same-origin"
  style="width:1280px;height:960px" src="__LAB__/"></iframe><script>
const frame = document.getElementById("lab");
const load = __LOAD__;
window.addEventListener("message", event => {
  if (event.source !== frame.contentWindow || event.origin !== "__LAB__") return;
  if ((event.data || {}).type === "menumotion.lab.ready")
    frame.contentWindow.postMessage(load, "__LAB__");
});
</script></body></html>"""
    return page.replace("__LAB__", lab_url).replace("__LOAD__", json.dumps(load)).encode("utf-8")


@contextmanager
def lab_servers(bundle: Path, load: dict[str, Any]) -> Iterator[str]:
    """Real lab_origin app on one loopback port, a synthetic Studio host on another."""
    import uvicorn
    from menumotion_api import lab_origin

    lab_port, host_port = free_port(), free_port()
    lab_url, host_url = f"http://127.0.0.1:{lab_port}", f"http://127.0.0.1:{host_port}"
    saved = (set(lab_origin.ALLOWED_HOSTS), lab_origin.LAB_CSP, lab_origin.GENERATED_CSP)
    lab_origin.ALLOWED_HOSTS.clear()
    lab_origin.ALLOWED_HOSTS.add(f"127.0.0.1:{lab_port}")
    lab_origin.LAB_CSP = lab_origin.LAB_CSP.replace(DEFAULT_HOST_ORIGIN, host_url)
    lab_origin.GENERATED_CSP = lab_origin.GENERATED_CSP.replace(DEFAULT_HOST_ORIGIN, host_url)
    body = host_page(lab_url, load)

    class Host(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return

    host = ThreadingHTTPServer(("127.0.0.1", host_port), Host)
    threading.Thread(target=host.serve_forever, daemon=True).start()
    with TemporaryDirectory(prefix="menumotion-generated-lab-") as scratch:
        served = Path(scratch) / "lab"
        shutil.copytree(bundle, served)
        # The bundle pins Studio's origin; point it at the synthetic host instead.
        for path in served.rglob("*"):
            if path.is_file() and path.suffix in {".html", ".js"}:
                text = path.read_text()
                if DEFAULT_HOST_ORIGIN in text:
                    path.write_text(text.replace(DEFAULT_HOST_ORIGIN, host_url))
        server = uvicorn.Server(
            uvicorn.Config(
                lab_origin.create_lab_app(served),
                host="127.0.0.1",
                port=lab_port,
                log_level="error",
                access_log=False,
            )
        )
        threading.Thread(target=server.run, daemon=True).start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("The lab origin did not start")
            yield host_url
        finally:
            server.should_exit = True
            host.shutdown()
            lab_origin.ALLOWED_HOSTS.clear()
            lab_origin.ALLOWED_HOSTS.update(saved[0])
            lab_origin.LAB_CSP, lab_origin.GENERATED_CSP = saved[1], saved[2]


class Checker:
    """Drives one loaded lab; collects errors instead of stopping at the first."""

    def __init__(self, lab: LabSpec, page: Any) -> None:
        from menumotion_api.planner.lab_expression import parse

        assert lab.module is not None
        self.lab, self.page = lab, page
        self.params = {param.id: param for param in lab.params}
        symbols = frozenset({*self.params, *lab.constants})
        self.outputs = {item.id: parse(item.expression, symbols) for item in lab.module.outputs}
        self.errors: list[str] = []
        self.controls: list[dict[str, Any]] = []
        self.checked_states = 0
        self.ready_seconds = 0.0

    def lab_frame(self) -> Any:
        """The lab app frame; StopIteration until it exists."""
        return next(iter(self.page.main_frame.child_frames))

    def generated(self) -> Any:
        # page.frames doesn't reliably list the opaque sandboxed frame; a frame locator
        # resolves it through the DOM instead.
        return self.page.frame_locator("iframe").frame_locator(
            'iframe[title="Generated interactive illustration"]'
        )

    def recorder(self) -> dict[str, Any]:
        return dict(self.lab_frame().evaluate("window.genlab"))

    def wait_ready(self) -> dict[str, Any]:
        """The frame's ready message (its controls()); raises if it never comes."""
        started = time.monotonic()
        deadline = started + READY_SECONDS
        while time.monotonic() < deadline:
            try:
                state = self.recorder()
            except StopIteration:
                state = {}
            if state.get("error"):
                raise AssertionError(f"Lab reported an error: {state['error'].get('message')}")
            if state.get("ready"):
                self.ready_seconds = round(time.monotonic() - started, 1)
                return dict(state["ready"])
            time.sleep(0.1)
        raise AssertionError(f"The generated lab was not ready within {READY_SECONDS} s")

    def expected(self, values: dict[str, float]) -> dict[str, float]:
        from menumotion_api.planner.lab_expression import evaluate

        inputs = {**self.lab.constants, **values}
        return {key: evaluate(node, inputs) for key, node in self.outputs.items()}

    def check_states(self, states: list[dict[str, Any]]) -> None:
        for state in states:
            self.checked_states += 1
            values = state.get("values", {})
            try:
                expected = self.expected(values)
            except Exception as error:  # noqa: BLE001 - reported, never raised
                self.errors.append(f"Reported values {values} can't be evaluated: {error}")
                continue
            for key, value in expected.items():
                shown = state.get("outputs", {}).get(key)
                module = state.get("module_outputs", {}).get(key)
                if shown is None or not close(shown, value):
                    self.errors.append(f"Output {key} is {shown}, expected {value} at {values}")
                if module is None or not close(module, value):
                    self.errors.append(
                        f"The module shows {key}={module}, but the model gives {value} at {values}"
                    )

    def locate(self, control: dict[str, Any]) -> Any:
        generated = self.generated()
        label = str(control.get("label", ""))
        for locator in (
            generated.get_by_label(label, exact=True),
            generated.get_by_label(label),
            generated.get_by_role("button", name=label),
        ):
            if label and locator.count():
                # A handle, not a locator: the label may change once operated
                # (e.g. "Pause" -> "Resume"), and the pointer step must find it again.
                return locator.first.element_handle()
        return None

    def kind_of(self, element: Any) -> str:
        return str(
            element.evaluate(
                "el => el.tagName === 'INPUT' ? 'input:' + el.type : el.tagName.toLowerCase()"
            )
        )

    def keyboard(self, element: Any, kind: str) -> None:
        if kind in {"input:range", "input:number"}:
            at_max = element.evaluate("el => Number(el.value) >= Number(el.max || Infinity)")
            if kind == "input:range":
                element.press("ArrowLeft" if at_max else "ArrowRight")
            else:
                element.press("ArrowDown" if at_max else "ArrowUp")
        elif kind == "input:checkbox":
            element.press("Space")
        elif kind == "select":
            last = element.evaluate("el => el.selectedIndex === el.options.length - 1")
            element.press("ArrowUp" if last else "ArrowDown")
        else:
            element.press("Enter")

    def pointer(self, element: Any, kind: str) -> None:
        if kind == "input:range":
            box = element.bounding_box()
            fraction = element.evaluate(
                "el => (Number(el.value) - Number(el.min || 0)) /"
                " ((Number(el.max || 100) - Number(el.min || 0)) || 1)"
            )
            target = 0.2 if fraction > 0.5 else 0.8
            self.page.mouse.click(box["x"] + box["width"] * target, box["y"] + box["height"] / 2)
        elif kind == "select":
            index = element.evaluate("el => el.selectedIndex")
            element.select_option(index=0 if index else 1)
        elif kind == "input:number":
            element.click()
            low = element.evaluate("el => Number(el.min || 0)")
            high = element.evaluate("el => Number(el.max || 1)")
            element.fill(str((low + high) / 2))
            element.dispatch_event("input")
        else:
            element.click()

    def act(self, control: dict[str, Any], how: str, element: Any, kind: str) -> list[Any]:
        before = len(self.recorder()["states"])
        (self.keyboard if how == "keyboard" else self.pointer)(element, kind)
        deadline = time.monotonic() + STATE_SECONDS
        parameter = control.get("kind") == "parameter"
        while time.monotonic() < deadline:
            if parameter and len(self.recorder()["states"]) > before:
                break
            time.sleep(0.1)
        if not parameter:
            time.sleep(0.4)  # give a misbehaving view control time to emit a state
        recorder = self.recorder()
        if recorder.get("error"):
            self.errors.append(
                f"Lab error after {how} on {control.get('id')}: {recorder['error'].get('message')}"
            )
        return list(recorder["states"][before:])

    def exercise(self, control: dict[str, Any]) -> None:
        identity, kind_name = str(control.get("id", "")), control.get("kind")
        result: dict[str, Any] = {"id": identity, "kind": kind_name, "passed": False}
        self.controls.append(result)
        problems_before = len(self.errors)
        if kind_name not in {"parameter", "view"}:
            self.errors.append(f"Control {identity} has unknown kind {kind_name!r}")
            return
        if kind_name == "parameter" and identity not in self.params:
            self.errors.append(f"Parameter control {identity} is not a lab parameter")
            return
        element = self.locate(control)
        if element is None:
            self.errors.append(
                f"Control {identity} has no element with accessible label {control.get('label')!r}"
            )
            return
        kind = self.kind_of(element)
        result["element"] = kind
        for how in ("keyboard", "pointer"):
            snapshot = self.recorder()["states"][-1:] or [{}]
            states = self.act(control, how, element, kind)
            self.check_states(states)
            if kind_name == "parameter":
                old = snapshot[0].get("values", {}).get(identity)
                if not states or states[-1].get("values", {}).get(identity) == old:
                    self.errors.append(
                        f"{how.capitalize()} input didn't change parameter {identity}"
                    )
            else:
                previous = snapshot[0]
                for state in states:
                    if state.get("values") != previous.get("values") or state.get(
                        "outputs"
                    ) != previous.get("outputs"):
                        self.errors.append(f"View control {identity} changed the model ({how})")
                        break
        result["passed"] = len(self.errors) == problems_before

    def run(self) -> dict[str, Any]:
        assert self.lab.module is not None
        ready = self.wait_ready()
        generated = self.generated()
        self.check_states(list(self.recorder()["states"]))
        declared = ready.get("controls")
        if not isinstance(declared, list):
            declared = []
            self.errors.append("controls() did not return a list")
        rendered = {str(c.get("id")) for c in declared if c.get("kind") == "parameter"}
        for missing in sorted(set(self.lab.module.controls) - rendered):
            self.errors.append(f"Parameter control {missing} is not offered by controls()")
        canvas = generated.locator("canvas")
        drawn = 0.0
        if canvas.count():
            image = Image.open(BytesIO(canvas.first.screenshot())).convert("RGB")
            drawn = drawn_fraction(image)
        if drawn < MIN_DRAWN_FRACTION:
            self.errors.append("The lab canvas is blank or missing")
        for control in declared[:32]:
            if isinstance(control, dict):
                self.exercise(control)
        if self.lab_frame().get_by_test_id("generated-output-warning").count():
            self.errors.append("The lab shows an output mismatch warning")
        return {
            "status": "failed" if self.errors else "passed",
            "errors": list(dict.fromkeys(self.errors))[:20],
            "controls": self.controls,
            "canvas_drawn_fraction": drawn,
            "states_checked": self.checked_states,
            "ready_seconds": self.ready_seconds,
        }


def exercise(lab: LabSpec, *, bundle: Path = BUNDLE) -> dict[str, Any]:
    """Run the check; returns a report with status passed, failed or skipped."""
    if lab.mode != "generated_module" or lab.module is None:
        return {"status": "failed", "errors": ["Not a generated_module lab"]}
    try:
        playwright = importlib.import_module("playwright.sync_api")
    except ImportError:
        return {"status": "skipped", "reason": "Playwright is not installed"}
    executable = shutil.which("google-chrome") or shutil.which("chromium")
    if executable is None:
        return {"status": "skipped", "reason": "Chrome or Chromium is not installed"}
    if not (bundle / "generated.html").is_file():
        return {"status": "skipped", "reason": "The lab bundle is not built (make lab-build)"}
    load = {
        "type": "menumotion.lab.load",
        "version": 1,
        "lab": lab.model_dump(mode="json"),
        "chapter": lab.chapters[0].id if lab.chapters else None,
        "results": {},
    }
    with lab_servers(bundle, load) as host_url, playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(
            executable_path=executable,
            args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"],
        )
        try:
            context = browser.new_context(reduced_motion="reduce")
            context.add_init_script(RECORDER)
            page = context.new_page()
            console: list[str] = []
            page.on("console", lambda m: console.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda error: console.append(str(error)))
            page.goto(host_url + "/")
            checker = Checker(lab, page)
            try:
                report = checker.run()
            except AssertionError as error:
                report = {"status": "failed", "errors": [str(error)], "controls": checker.controls}
            if console:
                report["status"] = "failed"
                report["errors"] = [*report.get("errors", []), *console][:20]
            return report
        finally:
            browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = exercise(LabSpec.model_validate_json(args.lab.read_text()))
    except Exception as error:  # noqa: BLE001 - the caller reads the report
        report = {"status": "failed", "errors": [f"Control check crashed: {error}"]}
    args.report.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
