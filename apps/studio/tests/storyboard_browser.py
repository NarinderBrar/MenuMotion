"""Built storyboard UI with synthetic API/audio; no live projects or model calls.

pnpm --filter @menumotion/studio build:app
uv run --locked --with playwright==1.56.0 python apps/studio/tests/storyboard_browser.py
"""

import io
import json
import shutil
import threading
import wave
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright
from menumotion_api.audio_response import audio_response
from menumotion_api.revision_rules import apply_patch, sealed_document
from menumotion_specs.canonical import seal
from menumotion_specs.models import EvidencePack

ROOT = Path(__file__).resolve().parents[3]
PID = "00000000-0000-4000-8000-000000000001"


def main():
    document = json.loads((ROOT / "packages/spec-types/fixtures/project-v1.json").read_text())
    document["project_id"] = PID
    document["page"]["title"] = "A long research project title about magnetically steered microbots " * 4
    template = document["storyboard"]["scenes"][0]
    scenes = []
    for index in range(3):
        scene = json.loads(json.dumps(template))
        scene.update(id=f"shot-{index + 1}", title=f"Synthetic shot {index + 1}",
                     content_hash=None, unresolved=[])
        scene["narration"] = dict(source="script", text=f"Synthetic narration {index + 1}.",
                                  start=index * 2, end=(index + 1) * 2)
        scenes.append(scene)
    document["storyboard"]["scenes"] = scenes
    figure = dict(kind="figure", id="source-figure", caption="Figure 1. Synthetic observation.",
                  evidence_label="model_output", source=dict(kind="page", artifact_hash="sha256:" + "a"*64,
                  page=1, quote="Figure 1. Synthetic observation."),
                  artifact=dict(name="source-figure", sha256="sha256:" + "b"*64, visibility="private"))
    document["evidence"]["items"].append(figure)
    document["evidence"] = seal(EvidencePack.model_validate(document["evidence"])).model_dump(mode="json")
    scenes[0]["sources"].append(dict(evidence_id="source-figure", anchor=figure["source"]))
    scenes[0]["visual"] = dict(adapter="manim", template="figure_callout@1",
                              params=dict(figure_id="source-figure", motion="none"))
    scenes[2]["visual"] = dict(adapter="blender", template="hero_object_closeup@1",
                              params=dict(object="tube_motor", cargo_count=5))
    source_assessments = [
        dict(figure_id="source-figure", kind="observation", renderer="source_image", reason="Synthetic image.")
    ]
    document = sealed_document(document, 1, None)
    scenes = document["storyboard"]["scenes"]
    draft = dict(version=0, base_revision=1, current_revision=1, document=document,
                 dirty=False, stale=False)
    voice = dict(id="voice-1", voice="af_heart", label="Heart", revision=1, status="queued",
                 artifact_id=None, audio_url=None, duration_s=6, matches_draft=True, warnings=[])
    narration = dict(preference=dict(mode="ai", voice="af_heart"), draft_version=0,
                     ai_voice=voice, uploaded=None, warning=None)
    previews = [dict(scene_id=s["id"], content_hash=s["content_hash"],
                     artifact_url="/v1/test-still", status="rendered", reason=None,
                     evidence_label="illustration") for s in scenes]
    clips = [dict(scene_id=s["id"], content_hash=s["content_hash"], start_s=i*2,
                  end_s=(i+1)*2, duration_s=2, artifact_url="/v1/test-still",
                  status="rendered", narration=s["narration"]["text"])
             for i, s in enumerate(scenes)]
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes(b"\0\0" * 6 * 24000)
    approvals = []
    unexpected = []
    production = dict(project_status="storyboard_review", runs=[], candidates=[])
    motion = dict(description="A schematic particle moves into a tube.", objects=[
        dict(id="tube", shape="capsule", label="Tube", x=65, y=45, width=28, height=12),
        dict(id="particle", shape="circle", label="Particle", x=10, y=45, width=5, height=5, accent=True),
        dict(id="source", shape="figure", figure_id="source-figure", label="Original figure", x=80, y=30, width=20, height=25),
    ], tracks=[dict(target="particle", property="x", keys=[dict(at=0, value=10), dict(at=1, value=65)])],
        beats=[dict(at=0, text="Particle approaches"), dict(at=0.5, text="Particle enters tube")])
    sketches = [dict(scene_id=s["id"], scene_hash=s["content_hash"], sketch=motion, figures={"source-figure": "/v1/test-still"}) for s in scenes]

    def route_api(route):
        path = urlparse(route.request.url).path
        suffix = path.removeprefix(f"/v1/projects/{PID}")
        if path == "/v1/test-still":
            return route.fulfill(content_type="image/svg+xml", body=(
                '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360">'
                '<rect width="640" height="360" fill="white"/>'
                '<path d="M40 300L300 50L600 300Z" fill="none" stroke="black"/></svg>'))
        if path == "/v1/test-audio":
            response = audio_response(buffer.getvalue(), route.request.headers.get("range"))
            return route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.body)
        if path == "/v1/ai-voices":
            result = dict(voices=[dict(id="af_heart", label="Heart")])
        elif suffix == "/draft":
            if route.request.method == "PATCH":
                payload = route.request.post_data_json
                assert payload["expected_version"] == draft["version"]
                draft.update(document=apply_patch(draft["document"], payload["patch"], figure_assessments=source_assessments),
                             version=draft["version"]+1, dirty=True)
                narration["draft_version"] = draft["version"]
            result = draft
        elif suffix == "/plan":
            result = dict(revision=1, blocking=False, issues=[], project_issues=[], key_topics=[],
                          source_review=dict(coverage=dict(version="1", issues=[], entries=[dict(
                              element="motion", label="Motion", status="covered", evidence_ids=[],
                              scene_ids=["shot-1"], reason="Covered", assessed=True)])),
                          outputs=dict(video=True, lab=False, page=False),
                          figure_images={"source-figure": "/v1/test-still"},
                          animatic=dict(fps=5, scenes=sketches),
                          simulation=dict(supported=False, missing_requirements=[]))
        elif suffix == "/production":
            result = production
        elif suffix == "/operation":
            result = dict(active=False, cancelled=False)
        elif suffix == "/storyboard-narration":
            result = narration
        elif suffix == "/previews":
            result = dict(previews=previews, timeline=dict(duration_s=6, clips=clips))
        elif suffix == "/change-requests":
            result = dict(requests_version=0, requests=[])
        elif suffix == "/change-batches":
            result = []
        elif suffix == "/approve":
            approvals.append(route.request.post_data_json)
            production["project_status"] = "generating"
            result = {}
        elif suffix == "/events/stream":
            return route.fulfill(content_type="text/event-stream", body=": synthetic\n\n")
        else:
            unexpected.append(path)
            return route.fulfill(status=404, json=dict(detail="Unexpected synthetic route"))
        route.fulfill(json=result)

    class QuietHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            path = urlparse(self.path).path
            if path.startswith("/projects/"):
                self.path = "/app/index.html"
            elif path.startswith("/assets/"):
                self.path = "/app" + path
            super().do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(
        QuietHandler, directory=str(ROOT / "apps/studio/dist")))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=shutil.which("google-chrome"))
            try:
                page = browser.new_page(viewport=dict(width=1440, height=1000))
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.route("**/v1/**", route_api)
                page.goto(f"http://127.0.0.1:{server.server_port}/projects/{PID}/storyboard?scene=shot-2")
                expect(page.get_by_role("article", name="Selected shot explanation")).to_contain_text("Synthetic narration 2.")
                approve = page.get_by_role("button", name="Render", exact=True)
                expect(approve).to_be_disabled()
                expect(page.get_by_role("tab", name="Lab", exact=True)).to_have_count(0)
                expect(page.get_by_role("tab", name="Page", exact=True)).to_have_count(0)
                # Figure treatments are chosen on Check Inputs; the storyboard has no picker.
                expect(page.get_by_text("Figure treatments")).to_have_count(0)
                voice.update(status="succeeded", artifact_id="synthetic-audio", audio_url="/v1/test-audio")
                expect(approve).to_be_enabled(timeout=10000)
                first = page.get_by_role("button", name="01 · Synthetic shot 1")
                second = page.get_by_role("button", name="02 · Synthetic shot 2")
                third = page.get_by_role("button", name="03 · Synthetic shot 3")
                play = page.get_by_role("button", name="Play storyboard", exact=True)
                pause = page.get_by_role("button", name="Pause storyboard", exact=True)
                position = page.get_by_label("Animatic position", exact=True)
                first.click()
                expect(play).to_be_visible()
                expect(position).to_have_value("0")
                # Long titles share the desktop row with the workflow controls.
                headings = page.locator(".subbar-left").bounding_box()
                controls = page.locator(".subbar-right").bounding_box()
                assert abs(headings["y"] - controls["y"]) < 20
                assert page.locator(".center-stage-deck .stage-player-box").evaluate(
                    "el => getComputedStyle(el).borderTopWidth") == "0px"
                assert page.locator(".animatic").evaluate(
                    "el => getComputedStyle(el).borderTopWidth") == "0px"
                coverage = page.locator("details").filter(has=page.get_by_text("Research coverage", exact=True))
                expect(coverage).not_to_have_attribute("open", "")
                inspector = page.locator(".scene-inspector-disclosure")
                expect(inspector).not_to_have_attribute("open", "")
                expect(page.get_by_label("Narration", exact=True)).to_be_hidden()
                grid = page.locator(".video-studio-grid").bounding_box()
                below = inspector.bounding_box()
                assert below["y"] >= grid["y"] + grid["height"]
                assert below["width"] >= grid["width"] - 1
                inspector.locator(":scope > summary").focus()
                page.keyboard.press("Enter")
                expect(page.get_by_label("Narration", exact=True)).to_be_visible()
                expect(page.get_by_role("switch", name="Realistic render")).to_have_count(0)
                third.click()
                expect(inspector.locator(".scene-summary-title")).to_have_text("Scene 03Synthetic shot 3")
                realistic = page.get_by_role("switch", name="Realistic render")
                expect(realistic).not_to_be_checked()
                realistic.check()
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
                assert draft["document"]["storyboard"]["scenes"][2]["visual"]["params"]["render_style"] == "realistic"
                first.click()
                expect(realistic).to_have_count(0)
                third.click()
                expect(realistic).to_be_checked()
                realistic.uncheck()
                expect(page.get_by_test_id("save-status")).to_contain_text("Draft saved.")
                assert draft["document"]["storyboard"]["scenes"][2]["visual"]["params"]["render_style"] == "shaded"
                first.click()
                second.click()
                expect(position).to_have_value("2")
                expect(play).to_be_visible()
                # A thumbnail inspects a still frame until Play is explicitly pressed.
                particle = page.locator('.animatic [data-sketch-object="particle"]')
                initial = particle.get_attribute("transform")
                page.wait_for_timeout(250)
                assert particle.get_attribute("transform") == initial
                expect(position).to_have_value("2")
                page.wait_for_function("() => document.querySelector('audio')?.paused === true")
                play.click()
                page.wait_for_function("() => { const a = document.querySelector('audio'); return a && !a.paused && a.currentTime > 2.1; }")
                initial = particle.get_attribute("transform")
                page.wait_for_function("initial => document.querySelector('.animatic [data-sketch-object=particle]').getAttribute('transform') !== initial", arg=initial)
                assert page.locator('.animatic svg[data-sketch-frame]').count() == 1
                assert page.locator(".animatic image").get_attribute("href") == "/v1/test-still"
                # Forward/backward jumps preserve playback and seek the audio too.
                third.click()
                expect(pause).to_be_visible()
                page.wait_for_function("() => { const a = document.querySelector('audio'); return a && !a.paused && a.currentTime >= 4 && a.currentTime < 5; }")
                expect(third).to_have_attribute("aria-pressed", "true")
                first.click()
                expect(pause).to_be_visible()
                page.wait_for_function("() => { const a = document.querySelector('audio'); return a && !a.paused && a.currentTime < 1; }")
                # Playback crosses scene boundaries and updates selection without looping.
                expect(second).to_have_attribute("aria-pressed", "true", timeout=4000)
                page.wait_for_function("() => document.querySelector('audio').currentTime > 2.3")
                # Record the actual seek event; polling can miss a 300 ms window
                # while the host is busy rendering the integration fixtures.
                page.evaluate("""() => {
                    window.storyboardSeeks = [];
                    const audio = document.querySelector('audio');
                    audio.addEventListener('seeking', () => {
                        window.storyboardSeeks.push(audio.currentTime);
                    });
                }""")
                second.click()
                page.wait_for_function("() => window.storyboardSeeks.some(time => time >= 2 && time < 2.3)")
                page.wait_for_function("() => !document.querySelector('audio').paused")
                expect(third).to_have_attribute("aria-pressed", "true", timeout=4000)
                # Selecting after pausing must not resume playback.
                pause.click()
                first.click()
                expect(play).to_be_visible()
                expect(position).to_have_value("0")
                page.wait_for_timeout(250)
                expect(position).to_have_value("0")
                captures = ROOT / '.cache/studio'
                captures.mkdir(parents=True, exist_ok=True)
                page.locator('.animatic').screenshot(path=str(captures / 'motion-sketch.png'))
                page.screenshot(path=str(captures / 'storyboard-workspace.png'), full_page=True)
                third.click()
                expect(position).to_have_value("4")
                play.click()
                expect(pause).to_be_visible()
                expect(play).to_be_visible(timeout=5000)
                assert float(position.input_value()) > 5.9
                page.set_viewport_size(dict(width=390, height=844))
                expect(inspector.locator(":scope > summary")).to_be_visible()
                expect(inspector.locator(".scene-evidence > summary")).to_contain_text("Evidence")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                inspector.locator(":scope > summary").click()
                expect(page.get_by_label("Narration", exact=True)).to_be_hidden()
                page.set_viewport_size(dict(width=1440, height=1000))
                # A cached recording must not allow approval after narration changes.
                voice["matches_draft"] = False
                expect(approve).to_be_disabled(timeout=10000)
                voice["matches_draft"] = True
                expect(approve).to_be_enabled(timeout=10000)
                approve.click()
                page.wait_for_url(f"**/projects/{PID}/render")
                expect(page.get_by_role("heading", name="Render", exact=True)).to_be_visible()
                assert approvals and approvals[0]["narration_mode"] == "ai"
                assert approvals[0]["voiceover_artifact_id"] == "synthetic-audio"
                assert not errors, errors
                assert not unexpected, unexpected
                print("PASS: animated object positions advance; pending/stale narration blocks approval; paused selection, playing seeks, continuous scene transitions, and synchronized audio; "
                      "video-only tabs; approved audio reaches render request.")
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
