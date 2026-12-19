"""Real browser retry/reload verification; only its own synthetic projects are removed."""

import io
import json
import os
import shutil
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

API = "http://127.0.0.1:8000"
# The Studio app; override to check a dev server (it has no CSP header).
APP = os.environ.get("MENUMOTION_URL", API)
ARTIFACTS = Path(".cache/studio")


def api(path, body=None, method="GET"):
    headers = {"X-MenuMotion-Local-Request": "1"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method=method,
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response) if response.status != 204 else None


def main():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    report = {"status": "failed", "checks": {}, "synthetic_projects_removed": False}
    projects = set()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("instructions.md", "Synthetic instructions; no manuscript.")
    payloads = [
        {
            "name": "synthetic.md",
            "mimeType": "text/markdown",
            "buffer": b"Synthetic manuscript for upload retry only.",
        },
        {"name": "bundle.zip", "mimeType": "application/zip", "buffer": archive.getvalue()},
        {
            "name": "<img onerror=alert(1)>.txt",
            "mimeType": "text/plain",
            "buffer": b"Synthetic filename rendering test.",
        },
    ]
    try:
        executable = shutil.which("google-chrome") or shutil.which("chromium")
        if not executable:
            raise RuntimeError("Local Chrome/Chromium is required")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            try:
                page = browser.new_page(viewport={"width": 1000, "height": 900})
                errors = []
                puts = []
                page.on("pageerror", lambda error: errors.append(str(error)))

                def response_received(response):
                    if response.url == APP + "/v1/synthetic-projects" and response.ok:
                        projects.add(response.json()["id"])

                page.on("response", response_received)

                def transfer(route):
                    if route.request.method == "PUT":
                        puts.append(True)
                        if len(puts) == 1:
                            route.abort("failed")
                            return
                    route.continue_()

                page.route("http://127.0.0.1:9000/**", transfer)
                response = page.goto(APP + "/upload?source=synthetic")
                assert response is not None and response.ok
                if APP == API:
                    assert "http://127.0.0.1:9000" in response.headers["content-security-policy"]
                # No form: choosing files starts the upload (owner, 2026-11-12).
                assert page.get_by_label("Project title").count() == 0
                page.get_by_label("ZIP package or individual file").set_input_files(payloads)
                retry = page.get_by_role("button", name="Retry synthetic.md", exact=True)
                expect(retry).to_be_visible(timeout=15000)
                # Wait for the initial batch before retrying the failed first file.
                expect(page.get_by_label("ZIP package or individual file")).to_be_enabled(
                    timeout=15000
                )
                retry.click()
                expect(page.get_by_role("status")).to_have_text(
                    "All files verified. Ingest your files, then choose research video "
                    "preferences. Put related files in one ZIP.",
                    timeout=15000,
                )
                assert len(projects) == 1
                project_id = next(iter(projects))
                records = api(f"/v1/projects/{project_id}/uploads")
                assert len(records) == 3 and all(row["status"] == "complete" for row in records)
                assert len({row["id"] for row in records}) == 3
                assert all(
                    row["preferences"]
                    == {
                        "audience": "specialist",
                        "duration_seconds": 300,
                        "include_lab": True,
                        "awaiting_video_preferences": True,
                        "research_video": None,
                    }
                    for row in records
                )
                assert api(f"/v1/projects/{project_id}/jobs") == []
                assert len(api(f"/v1/projects/{project_id}/artifacts")) == 3
                assert page.locator("#file-progress img").count() == 0
                assert not errors, errors
                report["checks"]["interruption_retry_same_records"] = True
                report["checks"]["preferences_and_filename_text"] = True
                report["checks"]["no_ingest_or_generation"] = True
                before = len(puts)
                page.reload()
                expect(page.get_by_label("ZIP package or individual file")).to_be_enabled(
                    timeout=15000
                )
                page.get_by_label("ZIP package or individual file").set_input_files(payloads)
                expect(page.get_by_role("status")).to_have_text(
                    "All files verified. Ingest your files, then choose research video "
                    "preferences. Put related files in one ZIP.",
                    timeout=15000,
                )
                assert len(puts) == before
                assert len(api(f"/v1/projects/{project_id}/uploads")) == 3
                report["checks"]["reload_reselection_no_duplicate_or_put"] = True
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.screenshot(path=str(ARTIFACTS / "upload-mobile.png"), full_page=True)
                report["checks"]["mobile_no_overflow"] = True
                report["browser_version"] = browser.version
            finally:
                browser.close()
        report["status"] = "passed"
    finally:
        # The browser is closed, its local transfer timeout is ten seconds, and
        # deletion waits for all issued URL/transfer holds before removing bytes.
        for project_id in projects:
            for row in api(f"/v1/projects/{project_id}/uploads"):
                if row["status"] == "pending":
                    api(f"/v1/uploads/{row['id']}/cancel", {}, "POST")
            deadline = time.monotonic() + 40
            while True:
                try:
                    api(f"/v1/projects/{project_id}", method="DELETE")
                    break
                except HTTPError as error:
                    if error.code != 409 or time.monotonic() > deadline:
                        raise
                    time.sleep(0.2)
        report["synthetic_projects_removed"] = True
        (ARTIFACTS / "upload-browser.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
