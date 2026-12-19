"""Real-browser figure choices with private-looking synthetic crops and fake APIs."""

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
    project, source = str(uuid4()), str(uuid4())
    images = {}
    figures = []
    for index, filename in enumerate(
        ["fig4_speed.png", "fig10_control_loop.png", "fig1_design.png", "fig8_survival.png"],
        start=1,
    ):
        artifact = str(uuid4())
        images[artifact] = Path(
            "evals/fixtures/janus-feedback/package/figures", filename
        ).read_bytes()
        figures.append(
            {
                "id": "fig-" + uuid4().hex,
                "artifact_id": artifact,
                "label": f"Figure {index}",
                "caption": f"Figure {index}. Synthetic research figure for the UI check.",
                "path": "manuscript.pdf",
                "page": index,
                "pages": [index],
                "treatment": "enhance",
            }
        )
    intake = {
        "status": "needs_input",
        "revision": 1,
        "upload_id": str(uuid4()),
        "video_preferences_pending": False,
        "report": {
            "figures": figures,
            "files": [
                {
                    "source_id": source,
                    "path": "manuscript.pdf",
                    "kind": "pdf",
                    "role": "manuscript",
                    "columns": {},
                    "sha256": "sha256:" + "a" * 64,
                    "profile_id": str(uuid4()),
                }
            ],
            "issues": [],
            "ready": False,
            "outputs": {"video": True, "lab": False, "page": False},
        },
        "corrections": {"video": "Saved video instructions.", "figures": {}},
        "jobs": [],
        "planning_request": None,
        "data_reading": "done",
        "paper_reading": {
            "status": "succeeded",
            "completed": 4,
            "total": 4,
            "brief": {
                "problem": None,
                "method": None,
                "findings": [],
                "limitations": [],
                "warnings": [],
            },
        },
    }
    saved = []
    fail_next = False

    def respond(route):
        nonlocal fail_next
        url = route.request.url
        if "/figures/" in url:
            route.fulfill(status=200, content_type="image/png", body=images[url.rsplit("/", 1)[1]])
            return
        if url.endswith("/intake/figures"):
            if fail_next:
                fail_next = False
                route.fulfill(
                    status=503,
                    content_type="application/json",
                    body=json.dumps({"detail": "Synthetic save failure. Try again."}),
                )
                return
            payload = route.request.post_data_json
            assert payload["revision"] == intake["revision"]
            saved.append(payload)
            intake["corrections"]["figures"][payload["figure_id"]] = payload["treatment"]
            next(figure for figure in figures if figure["id"] == payload["figure_id"])[
                "treatment"
            ] = payload["treatment"]
            intake["revision"] += 1
            body = intake
        elif url.endswith("/intake/reopen"):
            assert route.request.post_data_json["revision"] == intake["revision"]
            intake.update(status="needs_input", can_reopen=False, planning_request=None)
            intake["revision"] += 1
            body = intake
        elif url.endswith("/intake"):
            body = intake
        elif url.endswith("/operation"):
            body = {"active": False, "cancelled": False}
        else:
            body = {"id": project, "title": "Synthetic figure choices", "status": "needs_input"}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=shutil.which("google-chrome") or shutil.which("chromium")
        )
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route(f"**/v1/projects/{project}**", respond)
            page.goto(f"{APP}/projects/{project}/check")
            panel = page.locator("#figures-details")
            expect(panel).to_be_visible()
            assert panel.get_attribute("open") is None
            assert page.evaluate(
                "Boolean(document.querySelector('#manuscript-details').compareDocumentPosition("
                "document.querySelector('#figures-details')) & Node.DOCUMENT_POSITION_FOLLOWING)"
            )
            panel.locator("summary").click()
            expect(panel.locator("img")).to_have_count(4)
            page.locator("#video").fill("My unsaved instruction edit must survive figure autosave.")
            choices = panel.locator("select[data-figure-choice]")
            for choice in choices.all():
                expect(choice.locator("option")).to_have_count(3)
                expect(choice).to_have_value("original")
            for index, mode in enumerate(["exclude", "animate", "original", "original"]):
                choices.nth(index).select_option(mode)
                expect(choices.nth(index)).to_be_enabled()
                expect(page.locator("#video")).to_have_value(
                    "My unsaved instruction edit must survive figure autosave."
                )
            choices.nth(3).select_option("animate")
            expect(choices.nth(3)).to_be_enabled()
            assert len(saved) == 5 and intake["corrections"]["video"] == "Saved video instructions."
            animation = panel.locator("select[id$='-animation']").first
            animation.select_option("animate_original")
            expect(animation).to_be_enabled()
            assert saved[-1]["treatment"] == "animate_original"
            expect(panel.locator("img").first).to_be_visible()
            page.wait_for_function(
                "Array.from(document.querySelectorAll('#figures-details img')).every("
                "image => image.complete && image.naturalWidth > 0)"
            )
            panel.screenshot(path=str(ARTIFACTS / "figures-panel.png"))
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            panel.screenshot(path=str(ARTIFACTS / "figures-panel-mobile.png"))
            page.reload()
            panel.locator("summary").click()
            for index, mode in enumerate(["exclude", "animate", "original", "animate"]):
                expect(panel.locator("select[data-figure-choice]").nth(index)).to_have_value(mode)
            expect(panel.locator("select[id$='-animation']").first).to_have_value("animate_original")
            fail_next = True
            panel.locator("select[data-figure-choice]").first.select_option("original")
            expect(page.locator("#intake-status")).to_contain_text("Synthetic save failure")
            expect(panel.locator("select[data-figure-choice]").first).to_have_value("exclude")
            intake["status"] = "frozen"
            intake["planning_request"] = {"status": "queued"}
            page.reload()
            panel.locator("summary").click()
            for choice in panel.locator("select").all():
                expect(choice).to_be_disabled()
            expect(page.get_by_role("button", name="Edit inputs", exact=True)).to_have_count(0)
            intake["can_reopen"] = True
            intake["planning_request"] = {"status": "not_started", "message": "Cancelled by user"}
            page.reload()
            page.get_by_role("button", name="Edit inputs", exact=True).click()
            panel.locator("summary").click()
            choice = panel.locator("select[data-figure-choice]").first
            expect(choice).to_be_enabled()
            choice.select_option("original")
            expect(choice).to_be_enabled()
            assert saved[-1]["treatment"] == "original"
            expect(page.locator("#video")).to_have_value("Saved video instructions.")
            assert not errors, errors
            print(
                "Figures browser check passed: collapsed placement, real thumbnails, "
                "autosave, reload, edit preservation, mobile and frozen choices."
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
