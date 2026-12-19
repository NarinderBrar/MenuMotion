"""Offline lead check of the built reviewed lab, worker and both fallback paths.

Uses the thumbnail pipeline's loopback origins and CSP; no database or live stack.
Build with make lab-build first. No external network or inference calls.
"""

import json
import shutil
import subprocess
from pathlib import Path

from menumotion_agent.lab_thumbnail import HOST_PAGE, HOST_PORT, LAB_ORIGIN, lab_handler, serve

ROOT = Path(__file__).resolve().parents[3]


def main():
    try:
        from playwright.sync_api import expect, sync_playwright
    except ImportError:
        print("SKIP: Playwright unavailable")
        return
    executable = shutil.which("chromium") or shutil.which("google-chrome")
    bundle = ROOT / "apps/studio/dist/lab"
    if not executable or not (bundle / "index.html").exists():
        print("SKIP: Build the lab and install Chromium first")
        return
    fixture = json.loads(
        subprocess.check_output(
            ["node", "--experimental-strip-types", "apps/studio/tests/reviewed-lab-fixture.ts"],
            cwd=ROOT,
            text=True,
            timeout=30,
        )
    )
    # Route the synthetic host in-browser: never touch a live Studio on port 8000.
    server = serve(0, lab_handler(bundle))
    lab_origin = f"http://127.0.0.1:{server.server_port}"
    host_html = HOST_PAGE.decode().replace(LAB_ORIGIN, lab_origin)
    output = ROOT / ".cache/studio/reviewed-lab"
    output.mkdir(parents=True, exist_ok=True)
    reports = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=executable,
                args=[
                    "--disable-features=LocalNetworkAccessChecks,LocalNetworkAccessForNavigations"
                ],
            )
            try:
                for mode in ("worker", "no-workers", "no-webgl"):
                    context = browser.new_context(reduced_motion="reduce")
                    if mode == "no-workers":
                        context.add_init_script("window.Worker = undefined")
                    elif mode == "no-webgl":
                        context.add_init_script("""const original = HTMLCanvasElement.prototype.getContext;
                        HTMLCanvasElement.prototype.getContext = function(kind, ...args) {
                            return kind === 'webgl' ? null : original.call(this, kind, ...args);
                        };""")
                    context.route(
                        f"http://127.0.0.1:{HOST_PORT}/**",
                        lambda route: route.fulfill(content_type="text/html", body=host_html),
                    )
                    page = context.new_page()
                    errors, requests = [], []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("request", lambda request: requests.append(request.url))
                    page.goto(f"http://127.0.0.1:{HOST_PORT}/")
                    page.evaluate(
                        "load => window.startLab(load)",
                        {
                            "type": "menumotion.lab.load",
                            "version": 1,
                            "lab": fixture["lab"],
                            "chapter": "chapter0",
                            "results": {},
                        },
                    )
                    frame = page.frame_locator("iframe")
                    status = frame.get_by_test_id("simulation-status")
                    try:
                        expect(status).to_contain_text("Complete", timeout=20000)
                    except AssertionError:
                        print(
                            {
                                "mode": mode,
                                "errors": errors,
                                "requests": requests,
                                "events": page.evaluate("window.labEvents"),
                                "frames": [
                                    (f.url, f.locator("body").inner_text()) for f in page.frames
                                ],
                            }
                        )
                        raise
                    expected = fixture["expected"][1 if mode == "worker" else 0]
                    expect(status).to_contain_text(f"{expected['trials']} seeded trials")
                    expect(status).to_contain_text(f"G={expected['gain']:.4f}")
                    expect(frame.get_by_test_id("evidence-banner")).to_contain_text("Model output")
                    expect(frame.get_by_role("heading", name="Reference cases")).to_be_visible()
                    expect(frame.get_by_text("pass · Equation 3", exact=False)).to_be_visible()
                    if mode != "worker":
                        expect(frame.get_by_test_id("fallback-notice")).to_be_visible()
                    if mode == "worker":
                        lab_frame = page.frames[1]
                        reply = lab_frame.evaluate(
                            """async lab => {
                            const worker = new Worker('/reviewed-worker.js', {type: 'module'});
                            try {
                                return await new Promise(resolve => {
                                    worker.onmessage = e => resolve(e.data);
                                    worker.postMessage({id: 8, lab: {...lab, constants: {...lab.constants, trials: 513}}, preset: {}, fallback: false});
                                });
                            } finally { worker.terminate(); }
                        }""",
                            fixture["lab"],
                        )
                        assert reply["id"] == 8 and "error" in reply, reply
                    expect(frame.get_by_test_id("lab-chart")).to_be_visible()
                    frame.get_by_role("button", name="Age heading", exact=True).click()
                    expect(status).to_contain_text("Complete", timeout=20000)
                    slider = frame.get_by_role("slider", name="Heading age", exact=False)
                    expect(slider).to_have_value("20")
                    slider.focus()
                    slider.press("ArrowRight")
                    expect(slider).to_have_value("21")
                    frame.get_by_role("button", name="Pause", exact=True).click()
                    expect(status).to_contain_text("Paused")
                    frame.get_by_role("button", name="Reset", exact=True).click()
                    expect(slider).to_have_value("20")
                    expect(status).to_contain_text("Complete", timeout=20000)
                    page.screenshot(path=str(output / f"{mode}.png"), full_page=True)
                    assert not errors, errors
                    assert all(
                        url.startswith((f"http://127.0.0.1:{HOST_PORT}/", lab_origin + "/"))
                        for url in requests
                    ), requests
                    assert "menumotion.lab.error" not in page.evaluate("window.labEvents")
                    reports.append({"mode": mode, "status": status.inner_text(), "errors": errors})
                    context.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    (output / "report.json").write_text(json.dumps(reports, indent=2))
    print("PASS: reviewed lab worker, no-Workers and no-WebGL fallbacks")


if __name__ == "__main__":
    main()
