"""Check the preferences flow in a real browser with fake API responses only."""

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
    project, upload = str(uuid4()), str(uuid4())
    submitted = []
    ingested = False
    preferences = {
        "audience": "specialist",
        "duration_seconds": 300,
        "include_lab": True,
        "awaiting_video_preferences": True,
        "research_video": None,
    }
    intake = {
        "status": "needs_input",
        "revision": 1,
        "upload_id": upload,
        "video_preferences_pending": True,
        "report": {"files": [], "issues": [], "ready": False},
        "corrections": {},
        "jobs": [],
        "planning_request": None,
        "paper_reading": None,
        "data_reading": None,
    }

    def respond(route):
        url = route.request.url
        if url.endswith("/uploads"):
            body = [
                {
                    "id": upload,
                    "filename": "research.zip",
                    "declared_size": 100,
                    "declared_sha256": "sha256:" + "0" * 64,
                    "status": "complete",
                    "preferences": preferences,
                }
            ]
        elif url.endswith("/intake"):
            if route.request.method == "POST":
                payload = route.request.post_data_json
                if "preferences" in payload:
                    submitted.append(payload["preferences"])
                    intake["video_preferences_pending"] = False
            body = intake
            if not ingested:
                body = {
                    **intake,
                    "status": "parsing",
                    "jobs": [
                        {"kind": "safe_ingest", "status": "succeeded"},
                        {"kind": "parse_sources", "status": "leased"},
                    ],
                }
        else:
            body = {"id": project, "title": "Research preferences preview", "status": "needs_input"}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("google-chrome") or shutil.which("chromium")
        )
        try:
            page = browser.new_page(viewport={"width": 1100, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route(f"**/v1/projects/{project}**", respond)
            page.goto(f"{APP}/upload?project={project}")
            form = page.get_by_role("heading", name="Research video preferences")
            expect(page).to_have_url(f"{APP}/projects/{project}/check")
            expect(page.get_by_role("heading", name="Check your inputs")).to_be_visible()
            expect(form).not_to_be_visible()
            assert submitted == []
            ingested = True
            expect(form).to_be_visible()
            assert submitted == []
            page.reload()
            expect(form).to_be_visible()
            page.get_by_label("Students / learners", exact=True).check()
            page.get_by_label("Video length").select_option("120")
            page.get_by_label("Technical detail").select_option("accessible")
            page.get_by_label("On-screen text and captions", exact=True).check()
            page.get_by_label("Limitations", exact=True).check()
            page.screenshot(path=str(ARTIFACTS / "research-video-preferences.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(
                path=str(ARTIFACTS / "research-video-preferences-mobile.png"), full_page=True
            )
            page.get_by_role("button", name="Read files and draft instructions").click()
            expect(page).to_have_url(f"{APP}/projects/{project}/check")
            expect(form).not_to_be_visible()
            assert len(submitted) == 1
            chosen = submitted[0]
            assert chosen["duration_seconds"] == 120
            assert chosen["awaiting_video_preferences"] is False
            assert chosen["research_video"]["audience"] == "students"
            assert chosen["research_video"]["technical_detail"] == "accessible"
            assert chosen["research_video"]["narration"] == "silent"
            assert "Limitations" in chosen["research_video"]["sections"]
            assert not errors, errors
            print(
                "Preferences browser check passed: "
                "explicit submission, saved choices, mobile layout."
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
