"""Read-only live lab check; the lead runs this against the served stack.

MENUMOTION_WORKSPACE_PROJECT=<uuid> python3 apps/studio/tests/lab_browser.py
MENUMOTION_URL defaults to http://127.0.0.1:8000. No draft mutations.
Skips cleanly when the stack, suitable result fixture, or browser is unavailable.
"""

import ast
import json
import os
import shutil
import struct
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zipfile import ZipFile

BASE = os.environ.get("MENUMOTION_URL", "http://127.0.0.1:8000").rstrip("/")
PROJECT = os.environ.get("MENUMOTION_WORKSPACE_PROJECT", "")
ARTIFACTS = Path(__file__).resolve().parents[3] / ".cache" / "studio"


def get(path):
    with urlopen(BASE + path, timeout=10) as response:
        return response.read()


def numeric_columns(raw):
    """Read the same immutable NPZ independently, using only the Python stdlib."""
    with ZipFile(BytesIO(raw)) as archive:
        metadata = json.loads(archive.read("metadata.json"))
        columns = {}
        for name, column in metadata["columns"].items():
            if column["kind"] != "number":
                continue
            value = archive.read(name + ".npy")
            length = struct.unpack_from("<H", value, 8)[0]
            header = ast.literal_eval(value[10 : 10 + length].decode("ascii").strip())
            assert header["descr"] == "<f8"
            columns[name] = list(
                struct.unpack_from(f"<{metadata['row_count']}d", value, 10 + length)
            )
        return metadata, columns


def main():
    if not PROJECT:
        print("SKIP: Set MENUMOTION_WORKSPACE_PROJECT to a review project with built explorer results.")
        return 0
    try:
        from playwright.sync_api import expect, sync_playwright
    except ImportError:
        print("SKIP: Playwright is unavailable.")
        return 0
    executable = shutil.which("google-chrome") or shutil.which("chromium")
    if not executable:
        print("SKIP: Local Chrome/Chromium is unavailable.")
        return 0
    try:
        document = json.loads(get(f"/v1/projects/{PROJECT}/draft"))["document"]
        lab = document.get("lab")
        if (
            not lab
            or lab["mode"] != "data_explorer"
            or lab["template"] != "csv_explorer@1"
            or not lab["chapters"]
        ):
            print("SKIP: Project needs csv_explorer@1 chapters.")
            return 0
        refs = json.loads(get(f"/v1/projects/{PROJECT}/results"))["results"]
        chapter = next((item for item in lab["chapters"] if item["chart"]), lab["chapters"][0])
        chart = next(
            (item for item in lab["charts"] if item["id"] == chapter["chart"]),
            lab["charts"][0] if lab["charts"] else None,
        )
        if not chart or chart["dataset_id"] not in refs:
            print("SKIP: Build canonical results for a chapter chart first.")
            return 0
        metadata, columns = numeric_columns(
            get(f"/v1/projects/{PROJECT}/results/{refs[chart['dataset_id']]['sha256']}")
        )
        # Filters apply only to datasets that have the column; the chapter's own
        # visible controls must be real columns of its chart's dataset.
        if not all(
            name in columns for name in [chart["x"], *chart["y"], *chapter["visible_controls"]]
        ):
            print("SKIP: Fixture needs numeric chart axes and matching numeric filter columns.")
            return 0
        get(f"/projects/{PROJECT}/storyboard")
    except (URLError, HTTPError, TimeoutError) as error:
        print(f"SKIP: Stack or results unavailable: {error}")
        return 0
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "status": "failed",
        "checks": {},
        "requests": [],
    }
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            try:
                page = browser.new_page(viewport={"width": 1500, "height": 1100})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on(
                    "request",
                    lambda request: report["requests"].append(
                        {"url": request.url, "kind": request.resource_type}
                    ),
                )
                response = page.goto(f"{BASE}/projects/{PROJECT}/storyboard")
                assert response and response.ok
                page.get_by_role("tab", name="Lab", exact=True).click()
                page.get_by_role("button", name=f"Preview {chapter['title']}", exact=True).click()
                frame = page.frame_locator('iframe[title="Interactive lab chapter preview"]')
                count = frame.get_by_test_id("row-count").first
                expect(frame.get_by_test_id("lab-chart").first).to_be_visible(timeout=20000)
                lab_origin = (
                    page.locator('meta[name="menumotion-lab-origin"]').get_attribute("content")
                    or "http://127.0.0.1:8001"
                )
                label_items = [
                    item
                    for item in document["evidence"]["items"]
                    if item["id"] in {item["dataset_id"] for item in lab["charts"]}
                ]
                expected_banner = " · ".join(
                    text
                    for label, text in [
                        ("model_output", "Model output · computed, not measured"),
                        ("recorded_data", "Recorded data"),
                    ]
                    if any(item.get("evidence_label") == label for item in label_items)
                )
                expect(frame.get_by_test_id("evidence-banner")).to_have_text(expected_banner)
                report["checks"]["evidence_banner"] = True

                thresholds = {}
                own = {*chapter["visible_controls"], *chapter["preset"]}
                for param in (
                    item for item in lab["params"] if item["id"] in columns and item["id"] in own
                ):
                    values = sorted(
                        {
                            value
                            for value in columns[param["id"]]
                            if param["min"] <= value <= param["max"]
                        }
                    )
                    target = chapter["preset"].get(param["id"], param["default"])
                    thresholds[param["id"]] = min(
                        values, key=lambda value: (abs(value - target), value)
                    )

                def expected_rows():
                    return [
                        row
                        for row in range(metadata["row_count"])
                        if all(columns[key][row] <= value for key, value in thresholds.items())
                    ]

                def check_rows():
                    rows = expected_rows()
                    expect(count).to_have_text(f"{len(rows)} selected rows", timeout=15000)
                    if rows:
                        svg = frame.get_by_test_id("lab-chart").first
                        expect(svg.locator("circle")).to_have_count(len(rows) * len(chart["y"]))
                        assert svg.locator("circle").first.get_attribute("data-row") == str(rows[0])
                    return len(rows)

                initial = check_rows()
                assert initial > 0
                report["checks"]["real_canonical_rows"] = True
                controls = frame.locator("select")
                changed = False
                after_assets = len(report["requests"])
                for index in range(controls.count()):
                    control = controls.nth(index)
                    key = control.get_attribute("id").removeprefix("filter-")
                    options = control.locator("option")
                    original_value = control.input_value()
                    for option in [options.last, options.first]:
                        value = option.get_attribute("value")
                        control.select_option(value)
                        thresholds[key] = float(value)
                        if check_rows() != initial:
                            changed = True
                            break
                    if changed:
                        break
                    control.select_option(original_value)
                    thresholds[key] = float(original_value)
                assert changed, "Fixture needs a visible filter that changes selected rows"
                report["checks"]["filters_change_point_count"] = True
                frame.get_by_role("button", name="Pause", exact=True).click()
                paused = count.inner_text()
                control.select_option(original_value)
                expect(count).to_have_text(paused)
                frame.get_by_role("button", name="Resume", exact=True).click()
                thresholds[key] = float(original_value)
                check_rows()
                frame.get_by_role("button", name="Reset", exact=True).click()
                expect(count).to_have_text(f"{initial} selected rows")
                report["checks"]["pause_reset"] = True

                # Installed-listener regression probes: correct source but foreign origin,
                # exact origin but foreign source, and malformed type/version.
                lab_frame = page.locator("iframe").element_handle().content_frame()
                injected = {
                    "type": "menumotion.lab.load",
                    "version": 1,
                    "lab": lab,
                    "chapter": chapter["id"],
                    "results": {},
                }
                lab_frame.evaluate(
                    """({origin, data}) => {
                    window.dispatchEvent(new MessageEvent('message', {origin: 'https://foreign.invalid', source: parent, data}));
                    window.dispatchEvent(new MessageEvent('message', {origin, source: window, data}));
                    window.dispatchEvent(new MessageEvent('message', {origin, source: parent, data: {...data, version: 2}}));
                    window.dispatchEvent(new MessageEvent('message', {origin, source: parent, data: {...data, type: 'unknown'}}));
                }""",
                    {"origin": BASE, "data": injected},
                )
                lab_frame.evaluate(
                    "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                )
                expect(frame.get_by_test_id("evidence-banner")).to_have_text(expected_banner)
                expect(count).to_have_text(f"{initial} selected rows")
                report["checks"]["bad_messages_ignored"] = True
                # Static JS/CSS/document/worker assets are necessary to boot. There must
                # be no data connections, and no further lab requests on interaction.
                assert not [
                    item
                    for item in report["requests"]
                    if item["url"].startswith(lab_origin + "/")
                    and item["kind"] not in {"document", "script", "stylesheet", "other"}
                ]
                assert not [
                    item
                    for item in report["requests"][after_assets:]
                    if item["url"].startswith(lab_origin + "/")
                ]
                assert not [
                    item
                    for item in report["requests"]
                    if item["kind"] in {"fetch", "xhr"}
                    and not item["url"].startswith(BASE + "/v1/")
                ]
                report["checks"]["no_lab_data_or_runtime_network_requests"] = True
                frame.get_by_text("Selected rows · static data table", exact=True).first.click()
                expect(frame.get_by_role("table").first).to_be_visible()
                report["checks"]["static_table"] = True
                assert not errors, errors
                page.screenshot(path=str(ARTIFACTS / "lab-preview.png"), full_page=True)
                report["status"] = "passed"
            finally:
                browser.close()
    except Exception as error:
        report["error"] = str(error)
    destination = ARTIFACTS / "lab-browser.json"
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(destination)
    print(f"Lab browser check: {report['status']}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
