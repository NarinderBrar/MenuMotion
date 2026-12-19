"""Live workspace check. Use a disposable review project with at least two scenes.

MENUMOTION_WORKSPACE_PROJECT=<uuid> python3 apps/studio/tests/workspace_browser.py
Optional MENUMOTION_URL defaults to http://127.0.0.1:8000.
Skips when the project, stack, Playwright, or local browser is unavailable.
"""

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

BASE = os.environ.get("MENUMOTION_URL", "http://127.0.0.1:8000").rstrip("/")
PROJECT = os.environ.get("MENUMOTION_WORKSPACE_PROJECT", "")
ARTIFACTS = Path(__file__).resolve().parents[3] / ".cache" / "studio"


def api(path, method="GET", body=None):
    request = Request(BASE + path, method=method)
    if body is not None:
        request.add_header("Content-Type", "application/json")
        request.add_header("X-MenuMotion-Local-Request", "1")
        request.add_header("Idempotency-Key", str(uuid4()))
        request.data = json.dumps(body).encode()
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def main():
    if not PROJECT:
        print("SKIP: Set MENUMOTION_WORKSPACE_PROJECT to a disposable review project UUID.")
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
    path = f"/v1/projects/{PROJECT}/draft"
    try:
        before = api(path)
    except (URLError, HTTPError, TimeoutError) as error:
        print(f"SKIP: Review project or live stack unavailable: {error}")
        return 0
    original = before["document"]
    scenes = original["storyboard"]["scenes"]
    if len(scenes) < 2 or before["stale"]:
        print("SKIP: Project needs at least two scenes and a non-stale draft.")
        return 0
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    report = {"timestamp": datetime.now(UTC).isoformat(), "status": "failed", "requests": [], "checks": {}}
    saved_version = None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                page.on("request", lambda request: report["requests"].append({"method": request.method, "url": request.url}))
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                response = page.goto(f"{BASE}/projects/{PROJECT}/storyboard")
                if response is None or not response.ok:
                    raise RuntimeError("Workspace was not served successfully")
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
                expect(page.get_by_role("button", name="Render", exact=True)).to_be_disabled()
                report["checks"]["approval_disabled"] = True
                page.get_by_role("button", name="Move scene 1 down", exact=True).click()
                narration = scenes[0]["narration"]["text"] + " Browser autosave verification."
                page.get_by_label("Narration", exact=True).fill(narration)
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.", timeout=15000)
                saved = api(path)
                saved_version = saved["version"]
                assert saved["document"]["storyboard"]["scenes"][0]["id"] == scenes[1]["id"]
                assert saved["document"]["storyboard"]["scenes"][1]["id"] == scenes[0]["id"]
                page.reload()
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
                rows = page.locator("[data-scene-id]")
                expect(rows.nth(0)).to_have_attribute("data-scene-id", scenes[1]["id"])
                expect(rows.nth(1)).to_have_attribute("data-scene-id", scenes[0]["id"])
                rows.nth(1).get_by_role("button", pressed=False).first.click()
                expect(page.get_by_label("Narration", exact=True)).to_have_value(narration)
                report["checks"]["reorder_edit_autosave_reload"] = True
                page.screenshot(path=str(ARTIFACTS / "workspace.png"), full_page=True)
                page.set_viewport_size({"width": 375, "height": 800})
                panels = page.get_by_role("tablist", name="Workspace panels")
                panels.get_by_role("tab", name="Evidence", exact=True).click()
                expect(page.get_by_role("complementary", name="Evidence panel")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile overflow"
                report["checks"]["mobile_panels"] = True
                forbidden = [item for item in report["requests"] if re.search(r"/(llm|planner)(/|\?|$)", item["url"], re.I) or ("/plan" in item["url"] and item["method"] != "GET")]
                assert not forbidden, f"Forbidden model/planner requests: {forbidden}"
                assert not errors, f"Unhandled browser errors: {errors}"
                report["checks"]["no_llm_or_planner_calls"] = True
                report["status"] = "passed"
            finally:
                browser.close()
    except Exception as error:
        report["error"] = str(error)
    finally:
        # Restore only if this run still owns the version; never overwrite another writer.
        if saved_version is not None:
            try:
                current = api(path)
                if current["version"] != saved_version:
                    raise RuntimeError("Another writer changed the draft; restoration skipped")
                api(path, "PATCH", {"base_revision": current["base_revision"], "expected_version": current["version"], "patch": {"storyboard": original["storyboard"]}})
                report["restored"] = True
            except Exception as error:
                report["restore_error"] = str(error)
                report["status"] = "failed"
        destination = ARTIFACTS / "workspace-browser.json"
        destination.write_text(json.dumps(report, indent=2) + "\n")
        print(destination)
        print(f"Workspace browser check: {report['status']}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
