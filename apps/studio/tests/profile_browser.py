"""Exercise the real local profile UI and hostile-page requests; restore the name."""

import json
import os
import platform
import shutil
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

API = "http://127.0.0.1:8000"
# The Studio app; override to check a dev server.
APP = os.environ.get("MENUMOTION_URL", API)
ROOT = Path(__file__).resolve().parents[3]
ARTIFACTS = ROOT / ".cache" / "studio"


def profile(name=None):
    request = Request(API + "/v1/profile")
    if name is not None:
        request.method = "PUT"
        request.add_header("Content-Type", "application/json")
        request.add_header("X-MenuMotion-Local-Request", "1")
        request.data = json.dumps({"reviewer_name": name}).encode()
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class ForeignPage(BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"""<!doctype html><title>Foreign page</title>
        <a href="{API}/">Open Studio</a>
        <form action="{API}/v1/profile" method="post" enctype="text/plain">
          <input name="reviewer_name" value="Attacker">
          <button>Try form</button>
        </form>""".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def main():
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    before = profile()
    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "platform": platform.platform(),
        "status": "failed",
        "checks": {},
        "profile_restored": False,
    }
    server = ThreadingHTTPServer(("127.0.0.1", 0), ForeignPage)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    foreign = f"http://127.0.0.1:{server.server_port}"
    try:
        executable = shutil.which("google-chrome") or shutil.which("chromium")
        require(executable, "Local Chrome/Chromium is required")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=executable)
            try:
                report["browser_version"] = browser.version
                page = browser.new_page(viewport={"width": 1000, "height": 800})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                response = page.goto(APP + "/profile")
                require(response is not None and response.ok, "Studio did not load")
                report["studio_csp"] = response.headers.get("content-security-policy")
                expect(page.get_by_label("Reviewer name")).to_have_value(before["reviewer_name"])
                page.get_by_label("Reviewer name").fill("Browser verification reviewer")
                page.get_by_role("button", name="Save profile").click()
                expect(page.get_by_role("status")).to_have_text("Profile saved.")
                page.reload()
                expect(page.get_by_label("Reviewer name")).to_have_value(
                    "Browser verification reviewer"
                )
                require(profile()["user_id"] == before["user_id"], "Identity changed on save")
                report["checks"]["save_and_reload"] = True
                # Treat the name as text even when it contains markup.
                markup = '<img src=x onerror="window.__profileXss=true">'
                page.get_by_label("Reviewer name").fill(markup)
                page.get_by_role("button", name="Save profile").click()
                expect(page.get_by_role("status")).to_have_text("Profile saved.")
                page.reload()
                expect(page.get_by_label("Reviewer name")).to_have_value(markup)
                require(
                    not page.evaluate("Boolean(window.__profileXss)"), "Profile markup executed"
                )
                require(
                    page.locator('img[src="x"]').count() == 0,
                    "Profile markup became an HTML element",
                )
                report["checks"]["reviewer_name_is_text"] = True
                page.get_by_label("Reviewer name").fill("Browser verification reviewer")
                page.get_by_role("button", name="Save profile").click()
                expect(page.get_by_role("status")).to_have_text("Profile saved.")
                page.screenshot(path=str(ARTIFACTS / "profile.png"), full_page=True)
                page.set_viewport_size({"width": 375, "height": 800})
                require(
                    page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
                    "Mobile horizontal overflow",
                )
                report["checks"]["mobile_layout"] = True
                page.goto(foreign)
                rejected = page.evaluate(
                    """async url => {
                      try {
                        await fetch(url + '/v1/profile', {
                          method:'PUT', headers:{
                            'Content-Type':'application/json', 'X-MenuMotion-Local-Request':'1'
                          },
                          body: JSON.stringify({reviewer_name:'Attacker'})
                        });
                        return false;
                      } catch { return true; }
                    }""",
                    API,
                )
                # Browser CORS rejection hides the preflight from ordinary response events.
                # Check its HTTP policy separately, alongside the real browser fetch failure.
                preflight = page.request.fetch(
                    API + "/v1/profile",
                    method="OPTIONS",
                    headers={
                        "Origin": foreign,
                        "Access-Control-Request-Method": "PUT",
                        "Access-Control-Request-Headers": "Content-Type,X-MenuMotion-Local-Request",
                    },
                )
                require(
                    preflight.status == 403 and rejected,
                    "Foreign fetch preflight was not refused",
                )
                report["checks"]["foreign_fetch_refused"] = True
                with page.expect_response(
                    lambda r: r.url == API + "/v1/profile" and r.request.method == "POST"
                ) as blocked:
                    page.get_by_role("button", name="Try form").click()
                require(blocked.value.status == 403, "Foreign form was not refused")
                report["checks"]["foreign_form_refused"] = True
                page.goto(foreign)
                with page.expect_response(lambda r: r.url == API + "/") as blocked:
                    page.get_by_role("link", name="Open Studio").click()
                require(blocked.value.status == 403, "Foreign navigation was not refused")
                report["checks"]["foreign_navigation_refused"] = True
                after = profile()
                require(
                    after["reviewer_name"] == "Browser verification reviewer",
                    "Foreign page changed the name",
                )
                require(after["user_id"] == before["user_id"], "Foreign page changed identity")
                require(not errors, f"Unhandled page errors: {errors}")
                report["status"] = "passed"
            finally:
                browser.close()
    except Exception as error:
        report["error"] = str(error)
    finally:
        try:
            profile(before["reviewer_name"])
            require(profile() == before, "Original profile was not restored")
            report["profile_restored"] = True
        except Exception as error:
            report["status"] = "failed"
            report["restore_error"] = str(error)
        server.shutdown()
        server.server_close()
        thread.join()
        destination = ARTIFACTS / "profile-browser.json"
        destination.write_text(json.dumps(report, indent=2) + "\n")
        print(destination)
        print(f"Studio browser check: {report['status']}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
