"""Check live paper-reading progress and explicit Smart Prompt insertion with fake APIs."""

import json
import os
import shutil
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

APP = os.environ.get("MENUMOTION_URL", "http://127.0.0.1:8000")
ARTIFACTS = Path(".cache/studio")


def main():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    project = str(uuid4())
    intake = {
        "status": "needs_input",
        "revision": 1,
        "upload_id": str(uuid4()),
        "video_preferences_pending": False,
        "report": {
            "files": [
                {
                    "source_id": str(uuid4()),
                    "path": "paper.pdf",
                    "kind": "pdf",
                    "role": "manuscript",
                    "columns": {},
                    "sha256": "sha256:" + "a" * 64,
                    "profile_id": str(uuid4()),
                }
            ],
            "figures": [],
            "issues": [],
            "ready": False,
            "outputs": {"video": True, "lab": True, "page": False},
            "video": {"audience": "specialist", "target_duration_s": 180, "include_lab": True},
        },
        "corrections": {"duration_s": 300},
        "jobs": [],
        "planning_request": None,
        "data_reading": "done",
        "paper_reading": None,
    }

    def respond(route):
        url = route.request.url
        if url.endswith("/intake/manuscript"):
            body = {
                "documents": [
                    {
                        "source_id": "paper",
                        "path": "paper.pdf",
                        "pages": [
                            {
                                "page": 1,
                                "text": (
                                    "Detailed introduction.\n\nResearch context and objectives."
                                ),
                            },
                            {"page": 2, "text": "Detailed methods and experimental results."},
                            {"page": 3, "text": ""},
                        ],
                    }
                ]
            }
        elif url.endswith("/intake"):
            body = intake
        elif url.endswith("/operation"):
            body = {"active": False, "cancelled": False}
        else:
            body = {"id": project, "title": "Synthetic reading progress", "status": "needs_input"}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("google-chrome") or shutil.which("chromium")
        )
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 1000})
            page.set_default_timeout(10000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route(f"**/v1/projects/{project}**", respond)
            page.goto(f"{APP}/projects/{project}/check")
            progress = page.get_by_role("progressbar", name="Paper reading progress")
            expect(progress).to_be_visible()
            assert progress.get_attribute("value") is None
            expect(page.locator("#manuscript-details")).to_have_count(0)
            expect(page.locator("#figures-details")).to_have_count(0)
            expect(page.locator("#intake-form")).to_have_count(0)
            expect(page.get_by_text("AI reading", exact=True)).to_have_count(0)
            intake["paper_reading"] = {"status": "running", "completed": 3, "total": 8}
            expect(progress).to_have_attribute("value", "3")
            expect(progress).to_have_attribute("max", "8")
            expect(page.locator("#intake-status")).to_contain_text("3 of 8")
            intake["paper_reading"]["completed"] = 6
            expect(progress).to_have_attribute("value", "6")
            page.screenshot(path=str(ARTIFACTS / "paper-reading-progress.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(
                path=str(ARTIFACTS / "paper-reading-progress-mobile.png"), full_page=True
            )
            brief = {
                "problem": None,
                "method": None,
                "findings": [],
                "limitations": [],
                "warnings": [],
            }
            intake["paper_reading"] = {
                "status": "succeeded",
                "completed": 8,
                "total": 8,
                "brief": brief,
            }
            expect(progress).to_have_count(0)
            expect(page.locator("#manuscript-details")).to_be_visible()
            expect(page.locator("#figures-details")).to_be_visible()
            page.locator("#manuscript-details > summary").click()
            manuscript = page.get_by_role("region", name="Detailed manuscript text")
            expect(
                manuscript.get_by_text("Research context and objectives.", exact=False)
            ).to_be_visible()
            manuscript.get_by_text("Page 2", exact=True).click()
            expect(
                manuscript.get_by_text("Detailed methods and experimental results.")
            ).to_be_visible()
            manuscript.get_by_text("Page 3", exact=True).click()
            expect(
                manuscript.get_by_text("No extractable text was found on this page.")
            ).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(ARTIFACTS / "detailed-manuscript.png"), full_page=True)
            expect(page.locator("#video")).to_have_value("")
            expect(page.locator("#lab")).to_have_value("")
            expect(page.locator("#duration_s")).to_have_value("300")
            expect(page.locator("#duration_s option:checked")).to_have_text("5 minutes")
            expect(page.locator("#metadata")).to_contain_text("Target: 5 minutes")
            video_button = page.get_by_role("button", name="Smart Prompt for video instructions")
            video_button.click()
            expect(page.locator("#intake-status")).to_contain_text("not ready yet")
            expect(page.locator("#video")).to_have_value("")
            brief["instructions"] = {
                "video": "Video suggestion from the paper.",
                "lab": "Lab suggestion from the paper.",
            }
            video_button.click()
            expect(page.locator("#video")).to_have_value(brief["instructions"]["video"])
            expect(page.locator("#lab")).to_have_value("")
            expect(page.get_by_role("note")).to_have_count(1)
            page.locator("#video").fill("My edited video instructions.")
            page.get_by_role("button", name="Smart Prompt for lab instructions").click()
            expect(page.locator("#lab")).to_have_value(brief["instructions"]["lab"])
            expect(page.locator("#video")).to_have_value("My edited video instructions.")
            expect(page.get_by_role("note")).to_have_count(2)
            expect(page.locator("#duration_s")).to_have_value("300")
            page.screenshot(path=str(ARTIFACTS / "smart-prompts-explicit.png"), full_page=True)
            page.reload()
            expect(page.locator("#video")).to_have_value("")
            expect(page.locator("#lab")).to_have_value("")
            expect(page.get_by_role("note")).to_have_count(0)
            expect(page.locator("#duration_s")).to_have_value("300")
            page.locator("#video").fill("Keep this unsaved edit while progress updates.")
            intake["paper_reading"] = {"status": "running", "completed": 1, "total": 2}
            page.evaluate("window.dispatchEvent(new CustomEvent('menumotion:operation-control'))")
            expect(progress).to_have_attribute("value", "1")
            expect(page.locator("#manuscript-details")).to_have_count(0)
            intake["paper_reading"]["completed"] = 2
            expect(progress).to_have_attribute("value", "2")
            intake["paper_reading"] = {
                "status": "succeeded",
                "completed": 2,
                "total": 2,
                "brief": brief,
            }
            expect(page.locator("#video")).to_have_value(
                "Keep this unsaved edit while progress updates."
            )
            expect(page.locator("#lab")).to_have_value("")
            assert not errors, errors
            print(
                "Reading browser check passed: live progress, hidden panels, stable duration, "
                "explicit per-field Smart Prompts and preserved edits."
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
