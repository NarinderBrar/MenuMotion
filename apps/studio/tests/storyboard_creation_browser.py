"""Verify the intake-to-storyboard handoff using built assets and mocked APIs.

Build the Studio app first, then run with Python + Playwright installed.
No live project is modified.
"""
import json
import re
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

PROJECT = "aabbccdd-1234-1234-1234-123456789abc"
SECOND_PROJECT = "aabbccdd-1234-1234-1234-123456789abd"
DIST = Path(__file__).resolve().parents[1] / "dist"
ROOT = Path(__file__).resolve().parents[3]


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/workspace" or path.startswith("/workspace/"):
            self.send_error(404)
            return
        self.path = "/app/index.html" if path.startswith("/projects/") or path == "/" else "/app" + path if path.startswith("/assets/") else path
        super().do_GET()

    def log_message(self, *_args):
        pass


def nav_layout(page):
    return page.locator(".modern-top-navbar").evaluate("""e => {
        const css = getComputedStyle(e);
        const brand = getComputedStyle(e.querySelector('.brand-title'));
        const link = e.querySelector('.nav-item-link');
        return {height: e.getBoundingClientRect().height,
            padding: css.padding, brandSize: brand.fontSize,
            brandColor: brand.color,
            linkSize: link ? getComputedStyle(link).fontSize : ''};
    }""")


def heading_layout(page):
    return page.locator(".check-title-row h1").evaluate("""e => {
        const rect = e.getBoundingClientRect();
        return {x: rect.x, fontSize: getComputedStyle(e).fontSize};
    }""")


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(DIST)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    view = {"revision": 1, "status": "parsing", "jobs": [{"kind": "safe_ingest", "status": "succeeded"}, {"kind": "parse_sources", "status": "leased", "progress": "Reading paper.pdf"}], "report": {
        "files": [], "issues": [], "ready": True,
        "outputs": {"video": True, "lab": False, "page": False},
        "instructions": {"video": "Explain the paper"},
    }}
    production = {"project_status": "storyboard_review", "runs": [], "candidates": []}
    saved_drafts = {}
    patches = []
    save_mode = "ok"
    approvals = []
    planning_retries = []
    ready = False
    planning = {"status": "running", "message": "Writing video scenes", "progress": {"percentage": 47, "remaining_seconds": 240, "over_estimate": False, "basis": "recent_runs"}}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        writes = []
        documents = []
        page.on("request", lambda req: documents.append(req.url) if req.is_navigation_request() and req.frame == page.main_frame else None)

        def api(route):
            nonlocal ready, save_mode
            path = urlparse(route.request.url).path
            status = 200
            if path == "/v1/dashboard":
                result = {"projects": [{"id": pid, "title": title, "status": "storyboard_review", "verified_uploads": 1, "pending_uploads": 0, "attempt_count": 0, "max_attempts": 3, "resume": {"label": "Open storyboard", "href": f"/projects/{pid}/storyboard"}} for pid, title in [(PROJECT, "Test storyboard"), (SECOND_PROJECT, "Second project")]], "has_more": False}
            elif path.endswith("/ai-voices"):
                result = {"voices": [{"id": "af_heart", "label": "Heart"}]}
            elif path.endswith("/intake/start"):
                writes.append(route.request.method)
                view.update(status="frozen", planning_request=planning)
                result = view
            elif path.endswith("/intake/retry"):
                planning_retries.append(route.request.post_data_json)
                planning.update(status="running", message="Saving storyboard draft", retry_count=1, can_retry=False, failure=None)
                result = {**view, "planning_request": planning}
            elif path.endswith("/intake"):
                result = {**view, "planning_request": planning} if view["status"] == "frozen" else view
            elif path.endswith("/draft"):
                pid = path.split("/")[3]
                if route.request.method == "PATCH":
                    body = route.request.post_data_json
                    patches.append({"project": pid, **body})
                    if save_mode == "error":
                        route.fulfill(status=503, json={"detail": "Synthetic save unavailable"})
                        return
                    if save_mode == "conflict":
                        route.fulfill(status=409, json={"detail": {"message": "Synthetic draft conflict", "current": saved_drafts[pid], "diff": {"changed": True}}})
                        return
                    current = saved_drafts[pid]
                    current["document"].update(body["patch"])
                    current["version"] += 1
                    route.fulfill(json=current)
                    return
                if not ready:
                    status, result = 404, {"detail": "Project revision not found"}
                else:
                    result = {"version": 0, "base_revision": 1, "current_revision": 1, "dirty": False, "stale": False,
                              "document": {"project_id": PROJECT, "revision": 1,
                                           "brief": {"problem": "Q", "method": "M", "findings": [], "limitations": [], "unresolved_questions": []},
                                           "evidence": {"items": []}, "lab": None,
                                           "storyboard": {"scenes": [{"id": "one", "title": "First scene", "evidence_label": "illustration", "sources": [], "narration": {"start": 0, "end": 3, "text": "Example"}, "visual": {"adapter": "compositor", "template": "title", "params": {}}}]},
                                           "page": {"title": "Test storyboard", "sections": [], "authors": [], "citations": [], "licenses": [], "public_files": []}}}
                    result["document"]["project_id"] = pid
                    result["document"]["page"]["title"] = "Second project" if pid == SECOND_PROJECT else "Test storyboard"
                    result = saved_drafts.setdefault(pid, result)
            elif path.endswith("/change-batches"):
                result = []
            elif path.endswith("/change-requests"):
                result = {"requests": [], "requests_version": 0}
            elif path.endswith("/approve"):
                approvals.append(route.request.post_data_json)
                production.update(project_status="generating", runs=[{"id": "run-1", "status": "running", "composition_job": None, "scenes": {"one": [{"id": "job-1", "status": "leased", "error": None}]}}])
                result = {}
            elif path.endswith("/cancel"):
                production["runs"][0]["status"] = "cancelled"
                result = {"ok": True}
            elif "/retry/" in path:
                production["runs"][0]["scenes"]["one"][0]["status"] = "leased"
                result = {"ok": True}
            elif path.endswith("/production"):
                result = production
            elif path.endswith("/previews"):
                result = {"previews": [], "timeline": {"duration_s": 3, "clips": []}}
            elif path.endswith("/storyboard-narration"):
                result = {"preference": {"mode": "silent", "voice": "af_heart"}, "draft_version": 0, "ai_voice": None, "uploaded": None, "warning": None}
            elif path.endswith("/plan"):
                result = {"outputs": {"video": True, "lab": False, "page": False}, "issues": []}
            elif path.endswith("/events"):
                route.fulfill(status=200, content_type="text/event-stream", body="")
                return
            else:
                result = {"title": "Test storyboard", "status": "storyboard_review"}
            route.fulfill(status=status, content_type="application/json", body=json.dumps(result))

        page.route("**/v1/**", api)
        page.goto(f"{base}/projects/{PROJECT}/check")
        expect(page.get_by_role("button", name=re.compile(r"^(Create storyboard|Storyboard)$"))).to_be_visible()
        expect(page.get_by_role("navigation", name="Progress").locator("li")).to_have_count(4)
        expect(page.get_by_text("Writing round 1", exact=True)).to_have_count(0)
        expect(page.locator("#intake-status .live-status-dot.blinking")).to_be_visible()
        assert page.locator("#intake-status .blinking").evaluate("e => getComputedStyle(e).animationName") == "live-status-blink"
        page.emulate_media(reduced_motion="reduce")
        assert page.locator("#intake-status .blinking").evaluate("e => getComputedStyle(e).animationName") == "none"
        page.emulate_media(reduced_motion="no-preference")
        labels = page.get_by_role("navigation", name="Main navigation").inner_text()
        assert labels.index("Check Inputs") < labels.index("Storyboard")
        view.update(status="needs_input", jobs=[])
        expect(page.locator("#intake-status")).to_have_text("Everything is in place. Press Create storyboard.", timeout=10000)
        page.evaluate("window.__studioDocument = 'same-document'")
        before_navigation = len(documents)
        check_style = page.locator(".check-header").evaluate("e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).flexDirection]")
        check_nav = nav_layout(page)
        check_heading = heading_layout(page)
        page.screenshot(path=str(ROOT / ".cache/studio/check-aligned.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        check_mobile_nav = nav_layout(page)
        check_mobile_heading = heading_layout(page)
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.get_by_role("button", name=re.compile(r"^(Create storyboard|Storyboard)$")).click()
        page.wait_for_url(f"**/projects/{PROJECT}/storyboard")
        expect(page.get_by_role("status")).to_have_text("Writing video scenes")
        expect(page.get_by_role("progressbar", name="Overall storyboard progress")).to_have_attribute("value", "47")
        expect(page.get_by_text("Estimated time left: 3–6 min", exact=True)).to_be_visible()
        assert page.evaluate("window.__studioDocument") == "same-document"
        assert len(documents) == before_navigation, "Check-to-storyboard navigation reloaded the document"
        page.reload()
        expect(page.get_by_role("progressbar", name="Overall storyboard progress")).to_have_attribute("value", "47")
        planning["progress"].update(remaining_seconds=None, over_estimate=True)
        expect(page.get_by_text("Taking longer than estimated. Still working…", exact=True)).to_be_visible(timeout=10000)
        expect(page.get_by_role("progressbar", name="Overall storyboard progress")).to_have_attribute("value", "47")
        expect(page.locator(".stepper-item.active")).to_have_text("Create storyboard (in progress)")
        expect(page.get_by_role("navigation", name="Progress").locator("li")).to_have_count(4)
        expect(page.locator(".storyboard-progress-status .live-status-dot.blinking")).to_be_visible()
        assert nav_layout(page) == check_nav, "Storyboard progress changed the shared toolbar"
        assert heading_layout(page) == check_heading, "Storyboard title does not align with Check Inputs"
        page.set_viewport_size({"width": 390, "height": 844})
        assert nav_layout(page) == check_mobile_nav, "Mobile storyboard toolbar differs from Check Inputs"
        assert heading_layout(page) == check_mobile_heading, "Mobile storyboard title is misaligned"
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.screenshot(path=str(ROOT / ".cache/studio/storyboard-progress-mobile.png"), full_page=True)
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.screenshot(path=str(ROOT / ".cache/studio/storyboard-progress.png"), full_page=True)
        planning["message"] = "Checking storyboard evidence"
        expect(page.get_by_role("status")).to_have_text("Checking storyboard evidence", timeout=10000)
        expect(page.locator(".stepper-item.active")).to_have_text("Check storyboard (in progress)")
        assert writes == ["POST"], writes
        planning.update(status="not_started", message="Storyboard scenes stopped. Generated fields did not match the schema.", id="request-1", retry_count=0, can_retry=True, failure={"stage": "scenes", "code": "invalid_output", "message": "Storyboard scenes stopped. Generated fields did not match the schema.", "retryable": True, "issues": [{"path": "/scenes/0/sketch/objects/0/figure/figure_id", "code": "missing", "hint": "Provide a source figure ID."}]})
        expect(page.get_by_role("alert")).to_contain_text("Storyboard scenes stopped.", timeout=10000)
        expect(page.locator(".stepper-item.failed")).to_contain_text("Create storyboard")
        assert not planning_retries, "Paused stages must not retry automatically"
        expect(page.get_by_role("link", name="Back to Check Inputs")).to_be_visible()
        page.screenshot(path=str(ROOT / ".cache/studio/storyboard-progress-failed.png"), full_page=True)
        page.get_by_role("button", name="Retry failed stage", exact=True).click()
        expect(page.get_by_role("status")).to_have_text("Saving storyboard draft")
        assert planning_retries == [{"planning_request_id": "request-1", "retry_count": 0}]
        page.reload()
        expect(page.get_by_role("status")).to_have_text("Saving storyboard draft")
        planning.update(status="succeeded", message="Draft plan ready for review.")
        ready = True
        expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.", timeout=10000)
        assert nav_layout(page) == check_nav, "Editor CSS leaked into the shared toolbar"
        # SPA navigation drains pending autosaves; visiting the editor cannot leak its styles.
        page.evaluate("window.__studioDocument = 'editor-document'")
        before_navigation = len(documents)
        page.get_by_label("Narration", exact=True).fill("Persist before SPA navigation")
        page.get_by_role("link", name="✓ Check Inputs", exact=True).click()
        page.wait_for_url(f"**/projects/{PROJECT}/check")
        assert saved_drafts[PROJECT]["document"]["storyboard"]["scenes"][0]["narration"]["text"] == "Persist before SPA navigation"
        assert page.evaluate("window.__studioDocument") == "editor-document"
        assert len(documents) == before_navigation
        assert page.locator(".check-header").evaluate("e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).flexDirection]") == check_style
        assert nav_layout(page) == check_nav
        assert heading_layout(page) == check_heading
        page.get_by_role("link", name="▶ Storyboard", exact=True).click()
        page.wait_for_url(f"**/projects/{PROJECT}/storyboard")
        expect(page.get_by_label("Narration", exact=True)).to_have_value("Persist before SPA navigation")
        page.reload()
        expect(page.get_by_label("Narration", exact=True)).to_have_value("Persist before SPA navigation")
        # Errors and conflicts keep the user on the editor with their local text intact.
        for mode in ("error", "conflict"):
            save_mode = mode
            page.get_by_label("Narration", exact=True).fill(f"Unsaved {mode}")
            page.get_by_role("link", name="✓ Check Inputs", exact=True).click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_be_visible()
            expect(dialog.get_by_role("button", name="Leave without saving")).to_be_enabled()
            assert page.url.endswith(f"/projects/{PROJECT}/storyboard")
            expect(page.get_by_label("Narration", exact=True)).to_have_value(f"Unsaved {mode}")
            dialog.get_by_role("button", name="Stay in storyboard").click()
            save_mode = "ok"
            if mode == "conflict":
                page.get_by_role("button", name="Load latest", exact=True).click()
            else:
                page.get_by_role("button", name="Save draft", exact=True).click()
            expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
        # Discard is an explicit choice, never an automatic response to a failed save.
        save_mode = "error"
        page.get_by_label("Narration", exact=True).fill("Discard only after explicit choice")
        page.get_by_role("link", name="✓ Check Inputs", exact=True).click()
        dialog = page.get_by_role("dialog")
        expect(dialog.get_by_role("button", name="Leave without saving")).to_be_enabled()
        dialog.get_by_role("button", name="Leave without saving").click()
        page.wait_for_url(f"**/projects/{PROJECT}/check")
        save_mode = "ok"
        page.get_by_role("link", name="▶ Storyboard", exact=True).click()
        expect(page.get_by_label("Narration", exact=True)).to_have_value("Unsaved error")
        # Switching projects through the shared router must not retain the previous editor.
        page.evaluate("window.__studioDocument = 'project-switch'")
        page.get_by_role("link", name="Back to projects", exact=True).click()
        page.get_by_role("link", name="Second project", exact=True).click()
        page.wait_for_url(f"**/projects/{SECOND_PROJECT}/storyboard")
        expect(page.get_by_label("Narration", exact=True)).to_have_value("Example")
        expect(page.get_by_role("heading", name="Second project", exact=True)).to_be_visible()
        assert page.evaluate("window.__studioDocument") == "project-switch"
        page.go_back()
        expect(page.get_by_role("link", name="Test storyboard", exact=True)).to_be_visible()
        page.go_back()
        page.wait_for_url(f"**/projects/{PROJECT}/storyboard")
        expect(page.get_by_label("Narration", exact=True)).to_have_value("Unsaved error")
        page.go_forward()
        page.go_forward()
        page.wait_for_url(f"**/projects/{SECOND_PROJECT}/storyboard")
        expect(page.get_by_label("Narration", exact=True)).to_have_value("Example")
        page.get_by_role("link", name="Back to projects", exact=True).click()
        page.get_by_role("link", name="Test storyboard", exact=True).click()
        expect(page.get_by_label("Narration", exact=True)).to_have_value("Unsaved error")
        footer = page.locator("footer[aria-label='Storyboard actions']")
        render = footer.get_by_role("button", name="Render", exact=True)
        expect(render).to_be_enabled()
        expect(footer.get_by_role("button", name="💬 Request changes")).to_be_visible()
        expect(footer.get_by_role("button", name="⤓ Export ∨")).to_be_visible()
        expect(page.locator(".workspace-action-subbar").get_by_role("button")).to_have_count(0)
        captures = DIST.parents[2] / ".cache/studio"
        captures.mkdir(parents=True, exist_ok=True)
        footer.screenshot(path=str(captures / "storyboard-bottom-actions.png"))
        render.click()
        page.wait_for_url(f"**/projects/{PROJECT}/render")
        expect(page.get_by_role("heading", name="Render", exact=True)).to_be_visible()
        expect(page.get_by_role("status")).to_contain_text("Rendering 1. First scene")
        expect(page.get_by_role("progressbar", name="Scenes ready", exact=True)).to_have_attribute("value", "0")
        page.screenshot(path=str(captures / "render-progress.png"), full_page=True)
        assert len(approvals) == 1 and approvals[0]["narration_mode"] == "silent", approvals
        assert approvals[0]["expected_version"] == saved_drafts[PROJECT]["version"]
        page.reload()
        expect(page.get_by_role("heading", name="Render", exact=True)).to_be_visible()
        assert len(approvals) == 1, "Reload must not approve or start another render"
        production["runs"][0]["scenes"]["one"][0]["status"] = "failed"
        retry = page.get_by_role("button", name="Retry 1. First scene", exact=True)
        expect(retry).to_be_visible(timeout=10000)
        retry.click()
        expect(page.get_by_role("status")).to_contain_text("Rendering 1. First scene")
        page.get_by_role("button", name="Stop rendering", exact=True).click()
        expect(page.get_by_role("status")).to_have_text("Stopped.")
        run = production["runs"][0]
        run.update(status="succeeded", composition_job={"id": "compose-1", "status": "succeeded", "error": None})
        run["scenes"]["one"][0]["status"] = "succeeded"
        production.update(project_status="final_review", candidates=[{"id": "candidate-1", "content_hash": "hash-1"}])
        expect(page.get_by_role("link", name="Review finished video →")).to_be_visible(timeout=10000)
        expect(page.get_by_role("status")).to_have_text("Your video is ready.")
        expect(page.locator("#render-status .blinking")).to_have_count(0)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile page overflows horizontally"
        assert all(patch["project"] == PROJECT for patch in patches)
        old = page.request.get(f"{base}/workspace/?project={PROJECT}")
        assert old.status == 404 and "location" not in old.headers
        assert not errors, errors
        browser.close()
    server.shutdown()
    print("PASS: create storyboard handoff, four input steps, live tasks/subtasks, failure recovery, footer actions, Render navigation, retry/stop, completion, SPA autosave/error/conflict guards, project switching, history, refresh and mobile layout")


if __name__ == "__main__":
    main()
