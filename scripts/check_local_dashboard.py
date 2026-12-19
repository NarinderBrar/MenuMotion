"""Real Chromium reconnect, polling and server-backed resume; clean only owned fixtures."""

import hashlib
import importlib
import json
import shutil
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.check_local_parsing import api


def main() -> None:
    projects: list[str] = []
    report: dict[str, Any] = {"status": "failed", "checks": []}
    output = Path(".cache/dashboard")
    output.mkdir(parents=True, exist_ok=True)
    content = b"time_s,speed_um_per_s\n0,5\n1,7\n"

    def fixture(title: str) -> tuple[str, str]:
        project = api("/v1/synthetic-projects", {"title": title}, "POST", uuid4().hex)
        projects.append(project["id"])
        ticket = api(
            f"/v1/projects/{project['id']}/uploads",
            {
                "filename": "resume.csv",
                "size_bytes": len(content),
                "sha256": "sha256:" + hashlib.sha256(content).hexdigest(),
            },
            "POST",
            uuid4().hex,
        )
        return project["id"], ticket["upload"]["id"]

    try:
        primary, upload = fixture("Synthetic <img src=x onerror=alert(1)> activity " + uuid4().hex)
        resumable, resume_upload = fixture("Synthetic resume " + uuid4().hex)
        playwright_module = importlib.import_module("playwright.sync_api")
        executable = shutil.which("google-chrome") or shutil.which("chromium")
        assert executable, "Local Chrome/Chromium is required"
        with playwright_module.sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            try:
                report["browser_version"] = browser.version
                context = browser.new_context(viewport={"width": 1100, "height": 850})
                page = context.new_page()
                errors: list[str] = []
                wire_headers: list[str] = []
                frames_seen: list[dict[str, str]] = []
                cdp = context.new_cdp_session(page)
                cdp.send("Network.enable")

                def record_wire(params: dict[str, Any]) -> None:
                    for key, value in params["headers"].items():
                        if key.lower() == "last-event-id":
                            wire_headers.append(str(value))

                cdp.on("Network.requestWillBeSentExtraInfo", record_wire)
                cdp.on(
                    "Network.eventSourceMessageReceived",
                    lambda params: frames_seen.append(
                        {"request_id": params["requestId"], "event_id": params["eventId"]}
                    ),
                )
                page.on("pageerror", lambda error: errors.append(str(error)))

                dropped = False

                def end_initial_stream(route: Any) -> None:
                    nonlocal dropped
                    if dropped:
                        route.continue_()
                        return
                    dropped = True
                    events = api(f"/v1/projects/{primary}/events")["events"]
                    frames = "retry: 2000\n\n" + "".join(
                        f"id: {event['id']}\nevent: activity\ndata: {json.dumps(event)}\n\n"
                        for event in events
                    )
                    # Fault injection: EOF after real committed records. Subsequent
                    # requests pass through to the production streaming endpoint.
                    route.fulfill(status=200, content_type="text/event-stream", body=frames)

                page.route("**/events/stream*", end_initial_stream)
                expect = playwright_module.expect
                response = page.goto(f"http://127.0.0.1:8000/dashboard.html?project={primary}")
                assert (
                    response and "default-src 'none'" in response.headers["content-security-policy"]
                )
                card = page.locator(f'[data-project-id="{primary}"]')
                expect(card).to_contain_text("Stage: created")
                expect(page.locator('#activity li[data-event-id="2"]')).to_be_visible()
                initial = api(f"/v1/projects/{primary}/events")["next_cursor"]
                assert initial == "2"
                ticket = api(f"/v1/uploads/{upload}/retry", {}, "POST")
                with urlopen(Request(ticket["upload_url"], data=content, method="PUT"), timeout=10):
                    pass
                api(f"/v1/uploads/{upload}/complete", {}, "POST")
                queued = api(f"/v1/uploads/{upload}/ingest", {}, "POST")
                expected = api(f"/v1/projects/{primary}/events")["events"]
                last = expected[-1]["id"]
                expect(page.locator(f'#activity li[data-event-id="{last}"]')).to_be_visible(
                    timeout=15000
                )
                visible = page.locator("#activity li").evaluate_all(
                    "rows => rows.map(row => row.dataset.eventId)"
                )
                assert visible == [event["id"] for event in expected], (visible, expected)
                assert initial in wire_headers, (wire_headers, frames_seen)
                assert [frame["event_id"] for frame in frames_seen] == [
                    event["id"] for event in expected
                ], frames_seen
                report["reconnect_last_event_id"] = initial
                report["wire_event_ids"] = [frame["event_id"] for frame in frames_seen]
                expect(page.locator("#activity-status")).to_have_text("Live activity connected.")
                assert card.locator("img").count() == 0
                expect(card).to_contain_text("Stage: ingesting")
                report["checks"] += [
                    "native-last-event-id-reconnect",
                    "no-missing-or-duplicate-events",
                    "live-stage-cards",
                    "escaped-project-title",
                ]
                context.close()

                # A browser without EventSource uses exactly the same persisted log.
                fallback = browser.new_context(viewport={"width": 390, "height": 844})
                fallback.add_init_script("window.EventSource = undefined;")
                page = fallback.new_page()
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:8000/dashboard.html?project={primary}")
                expect(page.locator(f'#activity li[data-event-id="{last}"]')).to_be_visible(
                    timeout=10000
                )
                expect(page.locator("#activity-status")).to_contain_text("Checking every 3 seconds")
                api(f"/v1/projects/{primary}/jobs/{queued['job_id']}/cancel", {}, "POST")
                final_events = api(f"/v1/projects/{primary}/events")["events"]
                expect(
                    page.locator(f'#activity li[data-event-id="{final_events[-1]["id"]}"]')
                ).to_be_visible(timeout=10000)
                assert page.locator("#activity li").evaluate_all(
                    "rows => rows.map(row => row.dataset.eventId)"
                ) == [event["id"] for event in final_events]
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.screenshot(path=str(output / "dashboard-mobile.png"), full_page=True)
                report["checks"] += ["polling-fallback-replays-same-log", "mobile-layout"]

                page.evaluate("sessionStorage.clear()")
                card = page.locator(f'[data-project-id="{resumable}"]')
                card.get_by_role("link", name="Resume upload").click()
                expect(page.locator("#upload-status")).to_contain_text("Project restored")
                expect(page.locator("#file-progress")).to_contain_text(
                    "Reselect this original file"
                )
                page.get_by_label("ZIP package or individual file", exact=True).set_input_files(
                    {"name": "resume.csv", "mimeType": "text/csv", "buffer": content}
                )
                page.get_by_label("These files contain only synthetic data.").check()
                page.get_by_role("button", name="Upload files", exact=True).click()
                expect(page.locator("#upload-status")).to_contain_text(
                    "All files verified", timeout=15000
                )
                uploads = api(f"/v1/projects/{resumable}/uploads")
                assert (
                    len(uploads) == 1
                    and uploads[0]["id"] == resume_upload
                    and uploads[0]["status"] == "complete"
                )
                page.evaluate("sessionStorage.clear()")
                page.goto(f"http://127.0.0.1:8000/upload.html?project={resumable}")
                expect(page.get_by_role("button", name="Check inputs", exact=True)).to_be_visible()
                assert not errors, errors
                report["checks"] += [
                    "pending-upload-resume-without-browser-storage",
                    "verified-upload-resume-without-reupload",
                ]
                fallback.close()
                report["status"] = "passed"
            finally:
                browser.close()
    finally:
        for project in projects:
            for job in api(f"/v1/projects/{project}/jobs"):
                if job["status"] in {"queued", "leased"}:
                    api(f"/v1/projects/{project}/jobs/{job['id']}/cancel", {}, "POST")
            for upload in api(f"/v1/projects/{project}/uploads"):
                if upload["status"] == "pending":
                    api(f"/v1/uploads/{upload['id']}/cancel", {}, "POST")
            deadline = time.monotonic() + 40
            while True:
                try:
                    api(f"/v1/projects/{project}", method="DELETE")
                    break
                except HTTPError as error:
                    if error.code != 409 or time.monotonic() > deadline:
                        raise
                    time.sleep(0.2)
        report["synthetic_projects_removed"] = True
        (output / "browser.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
