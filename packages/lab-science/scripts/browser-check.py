"""Lead check: built browser worker versus Node under the existing lab CSP.

Build the lab, serve it using the existing lab origin, then run:
  env -u PYTHONPATH uv run --locked --all-packages --group render \
    python packages/lab-science/scripts/browser-check.py
MENUMOTION_LAB_URL defaults to http://127.0.0.1:8001. No database is needed.
Skips cleanly when the local origin or installed browser is unavailable.
"""

import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

ATOL, RTOL = 1e-9, 1e-10
BASE = os.environ.get("MENUMOTION_LAB_URL", "http://127.0.0.1:8001").rstrip("/")
ROOT = Path(__file__).resolve().parents[3]


def compare(actual, expected, path="reply"):
    if isinstance(expected, (float, int)) and not isinstance(expected, bool):
        assert isinstance(actual, (float, int)) and not isinstance(actual, bool), path
        assert math.isfinite(actual), path
        assert abs(actual - expected) <= ATOL + RTOL * abs(expected), path
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), path
        for index, value in enumerate(expected):
            compare(actual[index], value, f"{path}[{index}]")
    elif isinstance(expected, dict):
        assert isinstance(actual, dict) and actual.keys() == expected.keys(), path
        for key, value in expected.items():
            compare(actual[key], value, f"{path}.{key}")
    else:
        assert type(actual) is type(expected) and actual == expected, path


def main():
    # This check is local-only and makes no calls to the source example.
    assert urlsplit(BASE).hostname in {"localhost", "127.0.0.1"}
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP: Playwright is unavailable.")
        return
    executable = shutil.which("google-chrome") or shutil.which("chromium")
    if not executable:
        print("SKIP: Local Chrome/Chromium is unavailable.")
        return
    try:
        with urlopen(BASE + "/science-worker.js", timeout=5) as response:
            assert response.status == 200
            csp = response.headers.get("Content-Security-Policy", "")
            assert "connect-src 'none'" in csp and "worker-src 'self'" in csp
    except (URLError, TimeoutError):
        print("SKIP: Serve the built lab on MENUMOTION_LAB_URL first.")
        return
    fixtures = json.loads(
        subprocess.check_output(
            [
                "node",
                "--experimental-strip-types",
                str(Path(__file__).with_name("browser-cases.ts")),
            ],
            cwd=ROOT,
            text=True,
            timeout=30,
        )
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable)
        try:
            page = browser.new_page()
            errors = []
            requests = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: requests.append(request))
            response = page.goto(BASE + "/")
            assert response and response.ok
            assert "connect-src 'none'" in response.headers["content-security-policy"]
            replies = page.evaluate(
                """async requests => {
                const worker = new Worker('/science-worker.js', {type: 'module'});
                try {
                    const replies = [];
                    for (const request of requests) {
                        replies.push(await new Promise((resolve, reject) => {
                            const timer = setTimeout(() => reject(Error('worker timeout')), 20000);
                            worker.onmessage = event => {
                                clearTimeout(timer); resolve(event.data);
                            };
                            worker.onerror = event => {
                                clearTimeout(timer); reject(Error(event.message));
                            };
                            worker.postMessage(request);
                        }));
                    }
                    return replies;
                } finally { worker.terminate(); }
            }""",
                [item["request"] for item in fixtures],
            )
            assert len(replies) == len(fixtures)
            for reply, fixture in zip(replies, fixtures, strict=True):
                assert reply["ok"] is True
                compare(reply, fixture["reply"])
            assert not errors, errors
            assert all(
                urlsplit(request.url).netloc == urlsplit(BASE).netloc for request in requests
            )
            assert not any(
                request.resource_type in {"fetch", "xhr", "websocket"} for request in requests
            )
            print(
                f"PASS: {len(fixtures)} built-worker cases match Node; "
                f"atol={ATOL}, rtol={RTOL}; CSP intact."
            )
        finally:
            browser.close()


if __name__ == "__main__":
    main()
