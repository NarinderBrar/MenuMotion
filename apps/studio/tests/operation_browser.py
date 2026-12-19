"""Exercise cancellation on every workflow stage with fake API responses only."""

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
    operation = {"active": True, "cancelled": False}
    stage = "check"
    calls = []
    reject_cancel = False

    def respond(route):
        url = route.request.url.split("?")[0]
        status = 200
        if url.endswith("/operation/cancel"):
            calls.append("cancel")
            if reject_cancel:
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body=json.dumps({"detail": "Cancellation unavailable. Try again."}),
                )
                return
            operation.update(active=False, cancelled=True)
            body = operation
        elif url.endswith("/operation/resume"):
            calls.append("resume")
            operation.update(active=True, cancelled=False)
            body = operation
        elif url.endswith("/operation"):
            body = operation
        elif url.endswith("/draft"):
            status, body = 404, {"detail": "Draft is not ready."}
        elif url.endswith("/intake"):
            body = {
                "status": "frozen" if stage == "storyboard" else "needs_input",
                "revision": 1,
                "upload_id": str(uuid4()),
                "video_preferences_pending": stage == "check",
                "report": {"files": [], "issues": [], "ready": False},
                "corrections": {},
                "jobs": [],
                "paper_reading": None,
                "planning_request": {
                    "status": "not_started" if operation["cancelled"] else "running",
                    "message": "Creating storyboard",
                },
            }
        elif url.endswith("/production"):
            body = {
                "project_status": "generating",
                "runs": [
                    {
                        "id": "synthetic-run",
                        "status": "cancelled" if operation["cancelled"] else "running",
                        "scenes": {},
                        "composition_job": None,
                    }
                ],
                "candidates": [],
            }
        elif url.endswith("/final-review"):
            body = {
                "project_status": "final_review",
                "candidate": {
                    "id": "synthetic-candidate",
                    "revision": 1,
                    "video_url": "",
                    "ai_voice": False,
                },
                "scenes": [],
                "blocking_issues": [],
                "all_accepted": False,
                "final_approval": None,
            }
        elif "/events/stream" in url:
            route.fulfill(status=200, content_type="text/event-stream", body=": synthetic\n\n")
            return
        elif url.endswith("/releases"):
            body = {"releases": []}
        else:
            body = {
                "id": project,
                "title": "Synthetic cancellation preview",
                "status": "needs_input",
            }
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("google-chrome") or shutil.which("chromium")
        )
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route(f"**/v1/projects/{project}**", respond)
            for stage in ["check", "storyboard", "render", "review"]:
                operation.update(active=True, cancelled=False)
                page.goto(f"{APP}/projects/{project}/{stage}")
                cancel = page.get_by_role("button", name="Cancel operation", exact=True)
                expect(cancel).to_be_enabled()
                cancel.click()
                expect(
                    page.get_by_text("Operation cancelled. Completed work kept.", exact=True)
                ).to_be_visible()
                expect(page).to_have_url(f"{APP}/projects/{project}/{stage}")
                page.reload()
                resume = page.get_by_role("button", name="Resume operation", exact=True)
                expect(resume).to_be_enabled()
                if stage == "check":
                    page.screenshot(path=str(ARTIFACTS / "operation-cancelled.png"), full_page=True)
                    page.set_viewport_size({"width": 390, "height": 844})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.screenshot(
                        path=str(ARTIFACTS / "operation-cancelled-mobile.png"), full_page=True
                    )
                    page.set_viewport_size({"width": 1440, "height": 1000})
                resume.click()
                expect(
                    page.get_by_role("button", name="Cancel operation", exact=True)
                ).to_be_enabled()
            assert calls == ["cancel", "resume"] * 4
            operation.update(active=False, cancelled=False)
            page.reload()
            expect(page.get_by_role("button", name="Cancel operation", exact=True)).to_be_disabled()
            operation.update(active=True, cancelled=False)
            reject_cancel = True
            page.reload()
            cancel = page.get_by_role("button", name="Cancel operation", exact=True)
            expect(cancel).to_be_enabled()
            cancel.click()
            expect(
                page.get_by_role("alert").filter(has_text="Cancellation unavailable")
            ).to_be_visible()
            expect(cancel).to_be_enabled()
            assert not errors, errors
            print(
                "Operation browser check passed: all four stages, "
                "reload, resume, idle state and failure recovery."
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
