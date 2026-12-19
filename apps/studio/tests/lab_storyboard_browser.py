"""Live direct-edit/T12 check; restores the lab, including on assertion failure.

MENUMOTION_WORKSPACE_PROJECT=<disposable review UUID> make lab-storyboard-browser-check
Skips without the project, live stack, Playwright, or local Chromium. No model calls.
"""

import copy
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from uuid import uuid4

from workspace_browser import ARTIFACTS, BASE, PROJECT, api


def main():
    if not PROJECT:
        print("SKIP: Set MENUMOTION_WORKSPACE_PROJECT to a disposable review project UUID.")
        return 0
    try:
        import shutil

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
    original = before["document"]["lab"]
    if (
        before["stale"]
        or not original
        or original["mode"] != "data_explorer"
        or original["template"] != "csv_explorer@1"
        or len(original["chapters"]) < 2
        or not original["charts"]
    ):
        print("SKIP: Needs a non-stale data-explorer draft with two chapters and a chart.")
        return 0
    report = {"timestamp": datetime.now(UTC).isoformat(), "status": "failed", "checks": {}}
    requests = []
    owned = None
    errors = []
    ARTIFACTS.mkdir(parents=True, exist_ok=True)

    def record(response):
        nonlocal owned
        if response.request.method == "PATCH" and response.url == BASE + path and response.ok:
            owned = response.json()

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                page.on("response", record)
                page.on("request", lambda request: requests.append((request.method, request.url)))
                page.on("pageerror", lambda error: errors.append(str(error)))

                def saved_edit(action):
                    with page.expect_response(
                        lambda response: response.url == BASE + path
                        and response.request.method == "PATCH",
                        timeout=15000,
                    ) as result:
                        action()
                    assert result.value.ok, result.value.text()
                    record(result.value)
                    expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")

                def open_lab():
                    page.goto(f"{BASE}/projects/{PROJECT}/storyboard")
                    expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
                    page.get_by_role("tab", name="Lab", exact=True).click()

                open_lab()
                saved_edit(
                    lambda: page.get_by_role(
                        "button", name="Move chapter 1 down", exact=True
                    ).click()
                )
                assert (
                    owned["document"]["lab"]["chapters"][1]["id"] == original["chapters"][0]["id"]
                )
                rows = page.locator("[data-chapter-id]")
                rows.nth(1).get_by_role("button", pressed=True).focus()
                saved_edit(lambda: page.keyboard.press("Alt+ArrowUp"))
                assert (
                    owned["document"]["lab"]["chapters"][0]["id"] == original["chapters"][0]["id"]
                )
                text = original["chapters"][0]["takeaway"] + " Browser chapter verification."
                saved_edit(lambda: page.get_by_label("Takeaway", exact=True).fill(text))
                page.reload()
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
                page.get_by_role("tab", name="Lab", exact=True).click()
                expect(page.get_by_label("Takeaway", exact=True)).to_have_value(text)
                report["checks"]["button_keyboard_reorder_edit_reload"] = True

                count = len(owned["document"]["lab"]["chapters"])
                saved_edit(
                    lambda: page.get_by_role("button", name="Add chapter", exact=True).click()
                )
                assert len(owned["document"]["lab"]["chapters"]) == count + 1
                saved_edit(
                    lambda: page.get_by_role(
                        "button", name=f"Delete chapter {count + 1}", exact=True
                    ).click()
                )
                assert len(owned["document"]["lab"]["chapters"]) == count
                report["checks"]["add_delete"] = True
                saved_edit(
                    lambda: page.get_by_role("button", name="Add assumption", exact=True).click()
                )
                assumption_count = len(owned["document"]["lab"]["assumptions"])
                saved_edit(
                    lambda: page.get_by_label(f"Assumption {assumption_count}", exact=True).fill(
                        "Live check assumption."
                    )
                )
                saved_edit(
                    lambda: page.get_by_role(
                        "button", name=f"Delete assumption {assumption_count}", exact=True
                    ).click()
                )
                report["checks"]["assumptions"] = True

                params = owned["document"]["lab"]["params"]
                if params:
                    param = params[0]
                    minimum = page.get_by_label(f"{param['id']} min", exact=True)
                    minimum.fill(str(param["default"]))
                    page.get_by_role(
                        "button", name=f"Apply bounds for {param['id']}", exact=True
                    ).click()
                    expect(page.get_by_role("alert")).to_contain_text("min < default < max")
                    span = param["max"] - param["min"]
                    minimum.fill(str(param["min"] - span))
                    page.get_by_label(f"{param['id']} default", exact=True).fill(
                        str((param["min"] + param["max"]) / 2)
                    )
                    page.get_by_label(f"{param['id']} max", exact=True).fill(
                        str(param["max"] + span)
                    )
                    saved_edit(
                        lambda: page.get_by_role(
                            "button", name=f"Apply bounds for {param['id']}", exact=True
                        ).click()
                    )
                    report["checks"]["bounds_reject_invalid_save_valid"] = True
                else:
                    report["checks"]["bounds"] = (
                        "No parameters in this draft; covered by unit tests"
                    )

                # Stage the unbuildable request as a valid direct draft edit. T12 is
                # a manifest, not a saved LabSpec; no planner or paid model is used.
                expectation = json.loads(
                    (
                        Path(__file__).resolve().parents[3]
                        / "evals/variants/janus-feedback/T12.json"
                    ).read_text()
                )["expected"]
                assert expectation["fake_controls_allowed"] is False
                staged = copy.deepcopy(owned["document"]["lab"])
                chapter_id = "t12-" + uuid4().hex
                staged["chapters"].append(
                    {
                        "id": chapter_id,
                        "title": "T12 unsupported request",
                        "viewer_goal": "Simulate a mechanism no available template can build.",
                        "takeaway": "The requested mechanism is unsupported.",
                        "evidence_label": "illustration",
                        "chart": None,
                        "preset": {},
                        "visible_controls": [],
                        "sources": [],
                        "unresolved": [
                            {
                                "code": "unsupported_chapter",
                                "severity": "error",
                                "message": (
                                    "No template can build the requested mechanism. "
                                    "Nearest available alternative: a data explorer chart."
                                ),
                                "field_path": f"lab/chapters/{count}/chart",
                            }
                        ],
                    }
                )
                owned = api(
                    path,
                    "PATCH",
                    {
                        "base_revision": owned["base_revision"],
                        "expected_version": owned["version"],
                        "patch": {"lab": staged},
                    },
                )
                open_lab()
                page.locator(f'[data-chapter-id="{chapter_id}"] .item-select').click()
                inspector = page.get_by_role("region", name="Chapter inspector")
                expect(
                    inspector.get_by_role("heading", name="Unsupported chapter", exact=True)
                ).to_be_visible()
                expect(
                    inspector.get_by_text(
                        "No template can build the requested mechanism.", exact=True
                    )
                ).to_be_visible()
                expect(inspector.get_by_role("checkbox")).to_have_count(
                    len(before["document"]["evidence"]["items"])
                )
                saved_edit(
                    lambda: inspector.get_by_role(
                        "button", name="Use data-explorer alternative", exact=True
                    ).click()
                )
                converted = next(
                    chapter
                    for chapter in owned["document"]["lab"]["chapters"]
                    if chapter["id"] == chapter_id
                )
                assert converted["chart"] in {chart["id"] for chart in original["charts"]}
                assert converted["visible_controls"] == [] and converted["preset"] == {}
                assert "does not simulate" in converted["takeaway"]
                assert not converted["unresolved"]
                report["checks"]["t12_unsupported_no_controls_one_click_alternative"] = True
                expect(page.locator(".lab-thumbnails")).to_be_visible(timeout=15000)
                report["checks"]["thumbnails_mounted"] = True
                page.screenshot(path=str(ARTIFACTS / "lab-storyboard.png"), full_page=True)
                page.set_viewport_size({"width": 375, "height": 800})
                page.get_by_role("tablist", name="Workspace panels").get_by_role(
                    "tab", name="Inspector", exact=True
                ).click()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
                    "Mobile overflow"
                )
                report["checks"]["mobile_no_overflow"] = True
                assert not errors, errors
                assert not [
                    url
                    for method, url in requests
                    if re.search(r"/(llm|planner)(/|\?|$)", url, re.I)
                    or ("/plan" in url and method != "GET")
                ]
                report["checks"]["no_model_calls_or_browser_errors"] = True
                report["status"] = "passed"
            finally:
                browser.close()
    except Exception as error:
        report["error"] = str(error)
    finally:
        # Restore every acknowledged mutation, even when an intermediate assertion
        # failed. Version AND lab equality prevent clobbering another author.
        if owned is not None:
            try:
                current = api(path)
                if (
                    current["version"] != owned["version"]
                    or current["document"]["lab"] != owned["document"]["lab"]
                ):
                    raise RuntimeError("Another writer changed the draft; restoration skipped")
                restored = api(
                    path,
                    "PATCH",
                    {
                        "base_revision": current["base_revision"],
                        "expected_version": current["version"],
                        "patch": {"lab": original},
                    },
                )
                assert restored["document"]["lab"] == original
                report["restored"] = True
            except Exception as error:
                report["restore_error"] = str(error)
                report["status"] = "failed"
        destination = ARTIFACTS / "lab-storyboard-browser.json"
        destination.write_text(json.dumps(report, indent=2) + "\n")
        print(destination)
        print(f"Lab storyboard browser check: {report['status']}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
