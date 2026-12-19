"""Live preview smoke on a disposable review project with two renderable scenes.

MENUMOTION_WORKSPACE_PROJECT=<uuid> make previews-browser-check
Requires the stack, CPU worker and current render images. No model calls.
"""

import json
import os
import re
import shutil
import time
from copy import deepcopy
from pathlib import Path
from urllib.error import HTTPError, URLError

from workspace_browser import BASE, PROJECT, api

ARTIFACTS = Path(__file__).resolve().parents[3] / ".cache" / "studio"


def wait_ready(path, count, timeout=240):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = api(path)
        previews = result["previews"]
        if len(previews) == count and all(p["status"] == "rendered" for p in previews):
            return result
        if any(p["status"] in ("failed", "cancelled", "unsupported") for p in previews):
            raise RuntimeError(f"Preview failed: {previews}")
        time.sleep(1)
    raise RuntimeError("Preview worker did not finish before timeout")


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
    root = f"/v1/projects/{PROJECT}"
    try:
        before = api(root + "/draft")
    except (HTTPError, URLError, TimeoutError) as error:
        print(f"SKIP: Review project or stack unavailable: {error}")
        return 0
    original = before["document"]["storyboard"]
    scenes = original["scenes"]
    if len(scenes) < 2 or before["stale"]:
        print("SKIP: Project requires two scenes and a non-stale draft.")
        return 0
    # Pick a real editable parameter with a known valid change.
    target = next((s for s in scenes if (s.get("visual") or {}).get("template") in
                   ("title_card@1", "reference_card@1", "scatter_fit@1")), None)
    if target is None:
        print("SKIP: Include title_card, reference_card or scatter_fit for a parameter edit.")
        return 0
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    report = {"status": "failed", "requests": [], "checks": {}}
    edited_version = None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: report["requests"].append(
                    {"method": request.method, "url": request.url}))
                page.goto(f"{BASE}/projects/{PROJECT}/storyboard")
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
                ready = wait_ready(root + "/previews", len(scenes))
                # A retry must neither change identities nor queue more work.
                repeated = api(root + "/previews", "POST", {"draft_version": before["version"]})
                assert repeated["previews"] == ready["previews"]
                rows = page.locator("[data-scene-id]")
                expect(rows.locator("img")).to_have_count(len(scenes), timeout=15000)
                for image in rows.locator("img").all():
                    expect(image).to_be_visible()
                    assert image.evaluate("img => img.complete && img.naturalWidth > 0")
                report["checks"]["stills_arrive_and_reuse"] = True
                row = page.locator(f'[data-scene-id="{target["id"]}"]')
                row.locator("button.item-select").click()
                template = target["visual"]["template"]
                params = target["visual"]["params"]
                key, value = (("title", "Preview check") if template == "title_card@1"
                              else ("colour", (params.get("colour", 0x336699) + 1) % 0xFFFFFF)
                              if template == "reference_card@1" else ("fit", "none" if params["fit"] != "none" else "linear"))
                page.get_by_label(key, exact=True).fill(json.dumps(value))
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.", timeout=15000)
                saved = api(root + "/draft")
                edited_version = saved["version"]
                assert edited_version > before["version"]
                updated = wait_ready(root + "/previews", len(scenes))
                old = {p["scene_id"]: p for p in ready["previews"]}
                changed = [p["scene_id"] for p in updated["previews"]
                           if p["content_hash"] != old[p["scene_id"]]["content_hash"]]
                assert changed == [target["id"]]
                for preview in updated["previews"]:
                    if preview["scene_id"] != target["id"]:
                        assert preview["artifact_id"] == old[preview["scene_id"]]["artifact_id"]
                report["checks"]["one_scene_invalidation"] = True
                page.get_by_role("button", name="Play storyboard", exact=True).click()
                expect(page.get_by_role("button", name="Pause storyboard", exact=True)).to_be_visible()
                assert updated["timeline"]["duration_s"] == sum(
                    s["narration"]["end"] - s["narration"]["start"] for s in scenes)
                page.screenshot(path=str(ARTIFACTS / "previews.png"), full_page=True)
                forbidden = [r for r in report["requests"] if re.search(r"/(llm|planner)(/|\?|$)", r["url"])
                             or ("/plan" in r["url"] and r["method"] != "GET")]
                assert not forbidden, forbidden
                assert not errors, errors
                report["checks"]["animatic_and_no_model_calls"] = True
                report["status"] = "passed"
            finally:
                browser.close()
    except Exception as error:
        report["error"] = str(error)
    finally:
        if edited_version is not None:
            try:
                current = api(root + "/draft")
                if current["version"] != edited_version:
                    raise RuntimeError("Another writer changed the draft; restoration skipped")
                api(root + "/draft", "PATCH", {"base_revision": current["base_revision"],
                    "expected_version": current["version"], "patch": {"storyboard": deepcopy(original)}})
                report["restored"] = True
            except Exception as error:
                report["restore_error"] = str(error)
                report["status"] = "failed"
        destination = ARTIFACTS / "previews-browser.json"
        destination.write_text(json.dumps(report, indent=2) + "\n")
        print(f'{report["status"]}: {destination}')
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
