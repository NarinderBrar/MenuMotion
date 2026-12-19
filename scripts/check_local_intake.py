"""Real offline workers and optional browser exception flow; remove only this fixture."""

import argparse
import hashlib
import importlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.check_local_parsing import api, one_page_pdf


def main() -> None:
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--browser", action="store_true")
    args = arguments.parse_args()
    project = api(
        "/v1/synthetic-projects",
        {"title": "Synthetic intake smoke " + uuid4().hex},
        "POST",
        uuid4().hex,
    )
    project_id = project["id"]
    evidence = Path(".cache/intake")
    evidence.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {"status": "failed", "checks": []}
    try:
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr("manuscript.pdf", one_page_pdf())
            archive.writestr("data.csv", "particle_id,speed\n1,5\n2,7\n")
            archive.writestr(
                "instructions.md",
                (
                    "## Video instructions\nDescribe synthetic results. "
                    "<img src=x onerror=alert(1)>\n## Lab instructions\n"
                    "Explore supplied model-output CSVs.\n"
                ),
            )
        content = packed.getvalue()
        ticket = api(
            f"/v1/projects/{project_id}/uploads",
            {
                "filename": "synthetic.zip",
                "size_bytes": len(content),
                "sha256": "sha256:" + hashlib.sha256(content).hexdigest(),
            },
            "POST",
            uuid4().hex,
        )
        with urlopen(Request(ticket["upload_url"], data=content, method="PUT"), timeout=10):
            pass
        upload_id = ticket["upload"]["id"]
        api(f"/v1/uploads/{upload_id}/complete", {}, "POST")
        start = api(f"/v1/projects/{project_id}/intake", {"upload_id": upload_id}, "POST")
        assert start["status"] == "ingesting"
        for pool in ("ingest", "cpu"):
            token = api("/v1/worker-sessions", {"pool": pool, "project_id": project_id}, "POST")[
                "token"
            ]
            process = subprocess.run(
                [sys.executable, "-m", "menumotion_agent.main", "--once"],
                capture_output=True,
                timeout=270,
                env={"PATH": os.defpath, "PYTHONNOUSERSITE": "1", "MENUMOTION_WORKER_TOKEN": token},
            )
            assert process.returncode == 0, process.stderr.decode()[-2000:]
        intake = api(f"/v1/projects/{project_id}/intake")
        assert intake["status"] == "needs_input", intake
        assert {issue["code"] for issue in intake["report"]["issues"]} == {"missing_unit"}
        source = next(file for file in intake["report"]["files"] if file["path"] == "data.csv")
        corrections = {"sources": {source["source_id"]: {"units": {"speed": "µm/s"}}}}
        result["checks"].append("automatic-ingest-parse-and-unit-blocker")
        if args.browser:
            executable = shutil.which("google-chrome") or shutil.which("chromium")
            assert executable, "Local Chrome/Chromium required"
            playwright_module = importlib.import_module("playwright.sync_api")
            with playwright_module.sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=executable)
                try:
                    result["browser_version"] = browser.version
                    page = browser.new_page(viewport={"width": 1000, "height": 850})
                    errors: list[str] = []
                    page.on("pageerror", lambda error: errors.append(str(error)))

                    def dismiss_dialog(dialog: Any) -> None:
                        errors.append("Unexpected script dialog")
                        dialog.dismiss()

                    page.on("dialog", dismiss_dialog)
                    response = page.goto(f"http://127.0.0.1:8000/intake.html?project={project_id}")
                    assert (
                        response
                        and "default-src 'none'" in response.headers["content-security-policy"]
                    )
                    expect = playwright_module.expect
                    expect(page.get_by_role("button", name="Save corrections")).to_be_visible()
                    expect(page.get_by_label("Video instructions", exact=True)).to_have_value(
                        "Describe synthetic results. <img src=x onerror=alert(1)>"
                    )
                    link = page.get_by_role(
                        "link", name="Required: Parser reported missing unit for speed."
                    )
                    link.click()
                    unit = page.locator('[id="sources/' + source["source_id"] + '/units/speed"]')
                    expect(unit).to_be_focused()
                    unit.fill("µm/s")
                    # A concurrent save invalidates this page without discarding its typed value.
                    newer = api(
                        f"/v1/projects/{project_id}/intake",
                        {"revision": intake["revision"], "corrections": {}},
                        "PATCH",
                    )
                    page.get_by_role("button", name="Save corrections").click()
                    expect(page.get_by_role("status")).to_contain_text(
                        "Intake changed; reload before saving"
                    )
                    expect(unit).to_have_value("µm/s")
                    page.reload()
                    expect(page.get_by_role("button", name="Save corrections")).to_be_visible()
                    unit.fill("µm/s")
                    page.set_viewport_size({"width": 390, "height": 844})
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (
                        "Mobile page overflows"
                    )
                    page.get_by_role("button", name="Save corrections").click()
                    deadline = time.monotonic() + 10
                    ready = api(f"/v1/projects/{project_id}/intake")
                    while not ready["report"].get("ready"):
                        assert time.monotonic() < deadline, "Saved corrections did not clear"
                        time.sleep(0.2)
                        ready = api(f"/v1/projects/{project_id}/intake")
                    # Saving never starts planning; the author starts round 1.
                    assert ready["status"] == "needs_input" and ready["planning_request"] is None
                    api(
                        f"/v1/projects/{project_id}/intake/start",
                        {"revision": ready["revision"]},
                        "POST",
                    )
                    page.reload()
                    expect(page.get_by_role("status")).to_contain_text("Intake frozen")
                    expect(page.get_by_label("Video instructions", exact=True)).to_be_disabled()
                    page.screenshot(path=str(evidence / "frozen-mobile.png"), full_page=True)
                    assert not errors, errors
                    result["checks"] += [
                        "field-issue-links",
                        "stale-edit-preserves-input",
                        "escaped-author-text",
                        "mobile-layout",
                        "freeze-survives-reload",
                    ]
                    assert newer["revision"] > intake["revision"]
                finally:
                    browser.close()
        else:
            ready = api(
                f"/v1/projects/{project_id}/intake",
                {"revision": intake["revision"], "corrections": corrections},
                "PATCH",
            )
            assert ready["status"] == "needs_input" and ready["planning_request"] is None
            api(f"/v1/projects/{project_id}/intake/start", {"revision": ready["revision"]}, "POST")
        frozen = api(f"/v1/projects/{project_id}/intake")
        assert frozen["status"] == "frozen" and frozen["planning_request"]["status"] in {
            "queued",
            "running",
            "not_started",
        }
        assert api(f"/v1/projects/{project_id}")["status"] == "planning"
        assert len(frozen["jobs"]) == 2 and all(
            job["status"] == "succeeded" for job in frozen["jobs"]
        )
        assert (
            api(f"/v1/projects/{project_id}/intake", {"upload_id": upload_id}, "POST")[
                "planning_request"
            ]["id"]
            == frozen["planning_request"]["id"]
        )
        deadline = time.monotonic() + 40
        while frozen["planning_request"]["status"] in {"queued", "running"}:
            assert time.monotonic() < deadline, "Durable planning dispatcher did not run"
            time.sleep(0.2)
            frozen = api(f"/v1/projects/{project_id}/intake")
        assert frozen["planning_request"]["status"] == "not_started"
        assert "Planning not started" in frozen["planning_request"]["message"]
        profiles = api(f"/v1/projects/{project_id}/profiles")
        assert (
            next(
                profile for profile in profiles if profile["source_item_id"] == source["source_id"]
            )["report"]["columns"]["speed"]["unit"]
            is None
        )
        result["checks"] += [
            "atomic-frozen-planning-handoff",
            "parser-evidence-unchanged",
            "idempotent-start",
        ]
        result["status"] = "passed"
    finally:
        for job in api(f"/v1/projects/{project_id}/jobs"):
            if job["status"] in {"queued", "leased"}:
                api(f"/v1/projects/{project_id}/jobs/{job['id']}/cancel", {}, "POST")
        deadline = time.monotonic() + 40
        while True:
            try:
                api(f"/v1/projects/{project_id}", method="DELETE")
                break
            except HTTPError as error:
                if error.code != 409 or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        result["synthetic_project_removed"] = True
        (evidence / "live-worker.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
