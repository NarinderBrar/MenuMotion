"""S5 local browser checks. Playwright WebKit is not actual Safari."""

import argparse
import json
import platform
import selectors
import shutil
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
HOST = "http://127.0.0.1:4181"
LAB = "http://127.0.0.1:4180"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_guards(target, origin, source_expression, valid_data):
    """Inject MessageEvents to exercise each actual installed listener."""
    return target.evaluate(
        """({ origin, sourceExpression, validData }) => {
          const expectedSource = sourceExpression === 'parent' ? parent :
            document.getElementById('lab').contentWindow;
          const before = { ...window.__messageStats };
          for (const event of [
            { origin: 'http://foreign.invalid', source: expectedSource, data: validData },
            { origin, source: window, data: validData },
            { origin, source: expectedSource, data: { type: 'unknown' } },
          ]) {
            const message = new MessageEvent('message', { origin: event.origin, data: event.data });
            // Firefox's debugger realm cannot pass a WindowProxy to MessageEventInit.
            Object.defineProperty(message, 'source', { value: event.source });
            window.dispatchEvent(message);
          }
          const after = window.__messageStats;
          return {
            origin: after.origin === before.origin + 1,
            source: after.source === before.source + 1,
            schema: after.schema === before.schema + 1,
            accepted_unchanged: after.accepted === before.accepted,
          };
        }""",
        {"origin": origin, "sourceExpression": source_expression, "validData": valid_data},
    )


def run_browser(playwright, name, chromium):
    record = {"browser": name, "status": "failed", "is_actual_safari": False}
    browser = None
    try:
        options = {"headless": True}
        if name == "chrome":
            require(chromium, "Chrome/Chromium missing; use --chromium /path/to/browser")
            options["executable_path"] = chromium
        engine = playwright.chromium if name == "chrome" else getattr(playwright, name)
        browser = engine.launch(**options)
        record["version"] = browser.version
        context = browser.new_context()
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        requests = []
        context.on("request", lambda request: requests.append(request.url))
        with page.expect_response(
            lambda response: response.url == HOST + "/report" and response.request.method == "POST",
            timeout=30000,
        ) as saved:
            response = page.goto(HOST)
        require(response is not None and response.ok, "Host page failed")
        record["host_csp"] = response.headers.get("content-security-policy")
        require(saved.value.status == 204, "Host report save failed")
        report = page.evaluate("window.__report")
        record["report"] = report
        require(len(report["checks"]) == 7, "Required browser checks missing")
        require(all(check["pass"] is True for check in report["checks"]), "Browser check failed")
        require(page.get_by_role("status").inner_text() == "PASS", "Host did not show PASS")
        frame = page.frame(url=LAB + "/index.html")
        require(frame is not None, "Lab iframe missing")
        lab_response = context.request.get(LAB + "/index.html")
        record["lab_csp"] = lab_response.headers.get("content-security-policy")
        record["sandbox"] = page.locator("#lab").get_attribute("sandbox")
        require(record["sandbox"] == "allow-scripts allow-same-origin", "Sandbox changed")
        record["host_message_guards"] = check_guards(
            page, LAB, "iframe", {"type": "report", "checks": report["checks"]}
        )
        record["lab_message_guards"] = check_guards(frame, HOST, "parent", {"type": "run"})
        for key in ("host_message_guards", "lab_message_guards"):
            require(all(record[key].values()), f"Message guard failed: {key}")
        # Also deliver real postMessages from the legitimate sender with bad schemas.
        host_before = page.evaluate("window.__messageStats.schema")
        with page.expect_console_message(lambda message: message.text == "S5 host rejected schema"):
            frame.evaluate("origin => parent.postMessage({type:'report', checks:[]}, origin)", HOST)
        require(
            page.evaluate("window.__messageStats.schema") == host_before + 1,
            "Host schema guard failed",
        )
        lab_before = frame.evaluate("window.__messageStats.schema")
        with page.expect_console_message(lambda message: message.text == "S5 lab rejected schema"):
            page.evaluate(
                """origin => document.getElementById('lab').contentWindow.postMessage(
                    {type:'run', extra:true}, origin)""",
                LAB,
            )
        require(
            frame.evaluate("window.__messageStats.schema") == lab_before + 1,
            "Lab schema guard failed",
        )
        record["real_postmessage_schema_rejection"] = True
        for target, label, data in [
            (page, "host", {"type": "report", "checks": report["checks"]}),
            (frame, "lab", {"type": "run"}),
        ]:
            with page.expect_console_message(
                lambda message, label=label: message.text == f"S5 {label} rejected origin"
            ):
                target.evaluate("data => window.postMessage(data, location.origin)", data)
        record["real_postmessage_origin_rejection"] = True
        require(not errors, f"Unhandled browser errors: {errors}")
        record["loaded_assets"] = sorted(
            set(url for url in requests if not url.endswith("/report"))
        )
        require(LAB + "/worker.js" in requests, "Built worker asset not requested")
        require(LAB + "/lab.css" in requests, "Stylesheet asset not requested")
        record["status"] = "passed"
    except Exception as error:
        record["error"] = str(error)
    finally:
        if browser is not None:
            browser.close()
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browsers",
        nargs="+",
        choices=["chrome", "firefox", "webkit"],
        default=["chrome", "firefox", "webkit"],
    )
    parser.add_argument(
        "--chromium", default=shutil.which("google-chrome") or shutil.which("chromium")
    )
    args = parser.parse_args()
    result = {
        "spike": "S5",
        "timestamp": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "playwright": version("playwright"),
        "status": "failed",
        "task_1_8": "partial",
        "safari": {
            "status": "not_tested",
            "reason": "Actual Safari/macOS unavailable; WebKit is supplemental",
        },
        "browsers": [],
    }
    node = shutil.which("node")
    require(node, "Node is required for the local fixture server")
    server = subprocess.Popen([node, str(ROOT / "server.mjs")], stdout=subprocess.PIPE)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(server.stdout, selectors.EVENT_READ)
            require(selector.select(timeout=10), "Local server startup timed out")
            ready = server.stdout.readline()
        require(ready and json.loads(ready).get("type") == "ready", "Local server failed to start")
        with sync_playwright() as playwright:
            for name in args.browsers:
                record = run_browser(playwright, name, args.chromium)
                result["browsers"].append(record)
                print(f"{name}: {record['status']}")
        if all(record["status"] == "passed" for record in result["browsers"]):
            result["status"] = "passed"
    except Exception as error:
        result["error"] = str(error)
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        if server.stdout is not None:
            server.stdout.close()
        results = ROOT / "results"
        results.mkdir(exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        report = results / f"{stamp}.json"
        report.write_text(json.dumps(result, indent=2) + "\n")
        print(report)
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
