"""Exercise the installed CPU rendering tools without manuscript input."""

import subprocess
import tempfile
from pathlib import Path

import matplotlib
from manim import Circle, Scene, tempconfig
from playwright.sync_api import sync_playwright

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


class SmokeScene(Scene):
    def construct(self) -> None:
        self.add(Circle())
        self.wait(0.1)


with tempfile.TemporaryDirectory() as directory:
    output = Path(directory)
    plt.plot([0, 1], [0, 1])
    plt.savefig(output / "chart.png")
    plt.close()
    with tempconfig({"media_dir": directory, "quality": "low_quality", "disable_caching": True}):
        SmokeScene().render()
    subprocess.run(["ffmpeg", "-version"], check=True, stdout=subprocess.DEVNULL)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path="/usr/bin/chromium",
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = browser.new_page()
        page.set_content("<h1>MenuMotion CPU smoke test</h1>")
        page.screenshot(path=str(output / "browser.png"))
        browser.close()
    assert (output / "chart.png").stat().st_size > 0
    assert list(output.rglob("*.mp4"))
    assert (output / "browser.png").stat().st_size > 0
print("CPU smoke passed: Matplotlib, Manim, ffmpeg and Chromium.")
