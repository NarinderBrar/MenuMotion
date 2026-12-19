"""Decode exported lifecycle clips and retain timed frames for scientific review.

The pixel checks establish static/guided behavior, not scientific author acceptance.
"""

import argparse
import json
import os
import subprocess
from pathlib import Path

from menumotion_agent.adapters.reference import digest
from PIL import Image, ImageChops, ImageDraw, ImageStat

from scripts.check_detailed_rendering import encode


def probe(directory: Path) -> dict[str, object]:
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--runtime",
            "runsc",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            "256m",
            "--cpus",
            "1",
            "--pids-limit",
            "64",
            "--mount",
            f"type=bind,src={directory.resolve()},dst=/benchmark,readonly",
            "--workdir",
            "/benchmark",
            "--entrypoint",
            "ffprobe",
            "menumotion-compose:local",
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,avg_frame_rate,nb_read_frames:format=duration",
            "-of",
            "json",
            "video.mp4",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    metadata = json.loads(result.stdout)
    stream = metadata["streams"][0]
    assert (stream["width"], stream["height"]) == (1920, 1080)
    assert stream["avg_frame_rate"] == "30/1"
    assert int(stream["nb_read_frames"]) == 120
    assert abs(float(metadata["format"]["duration"]) - 4) <= 1 / 30
    return {
        "frames": int(stream["nb_read_frames"]),
        "fps": stream["avg_frame_rate"],
        "duration_s": float(metadata["format"]["duration"]),
    }


def difference(first: Image.Image, second: Image.Image) -> float:
    delta = ImageChops.difference(first, second).crop((0, 80, 1920, 900))
    return float(sum(ImageStat.Stat(delta).mean) / 3)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", type=Path, nargs="+")
    args = parser.parse_args()
    for directory in args.directories:
        candidate = json.loads((directory / "candidate.json").read_text())
        lifecycle = json.loads((directory / "report.json").read_text())
        assert lifecycle["status"] == "passed"
        raw = (directory / "video.mp4").read_bytes()
        assert digest(raw) == lifecycle["video_sha256"]
        assert digest(raw) == candidate["manifest"]["composition"]["video.mp4"]["sha256"]
        actual_video = probe(directory)
        frame_numbers = [0, 15, 30, 59, 60, 75, 90, 119]
        selection = "+".join(f"eq(n\\,{frame})" for frame in frame_numbers)
        encode(
            [
                "-i",
                "video.mp4",
                "-vf",
                f"select={selection}",
                "-fps_mode",
                "vfr",
                "review-%02d.png",
            ],
            directory,
        )
        frames = sorted(directory.glob("review-*.png"))
        duration = sum(s["production"]["duration_s"] for s in candidate["manifest"]["scenes"])
        assert len(frames) == round(duration * 2) == 8
        samples = []
        for path in frames:
            with Image.open(path) as image:
                assert image.size == (1920, 1080)
                samples.append(image.convert("RGB"))
        # Interior pixels exclude the evidence footer; compare reading holds away
        # from scene boundaries, using decoded export pixels rather than plan state.
        original_delta = difference(samples[1], samples[2])
        guided_delta = difference(samples[5], samples[6])
        with Image.open(directory / "preview-1.png") as preview:
            whole_source = preview.crop((0, 0, preview.width, round(preview.width * 9 / 16)))
            # Compare framing at a shared lower resolution. Upscaling preview text
            # to 1080p instead measures tier-dependent rasterization/antialiasing.
            framing_size = (480, 270)
            original = whole_source.convert("RGB").resize(framing_size, Image.Resampling.LANCZOS)
            ending = samples[7].resize(framing_size, Image.Resampling.LANCZOS)
            delta = ImageChops.difference(original, ending).crop((0, 20, 480, 225))
            ending_delta = float(sum(ImageStat.Stat(delta).mean) / 3)
        assert original_delta < 1, original_delta
        assert guided_delta > 0.1, guided_delta
        assert ending_delta < 3, ending_delta
        sheet = Image.new("RGB", (1920, 600), "#101827")
        draw = ImageDraw.Draw(sheet)
        for index, path in enumerate(frames):
            with Image.open(path) as image:
                sheet.paste(
                    image.convert("RGB").resize((480, 270)), ((index % 4) * 480, (index // 4) * 300)
                )
            draw.text(
                ((index % 4) * 480 + 8, (index // 4) * 300 + 277),
                f"{'Keep original' if index < 4 else 'Animate original'}: "
                f"{frame_numbers[index] / 30:.2f} s",
                fill="white",
            )
        sheet.save(directory / "contact-sheet.png")
        report = {
            "status": "passed",
            "video_sha256": digest(raw),
            "duration_s": duration,
            "decoded_samples": len(frames),
            "sample_frames": frame_numbers,
            "resolution": [1920, 1080],
            "actual_video": actual_video,
            "static_hold_mean_rgb_delta": original_delta,
            "guided_action_mean_rgb_delta": guided_delta,
            "whole_source_ending_mean_rgb_delta": ending_delta,
            "ending_framing_comparison_resolution": list(framing_size),
            "author_acceptance": "pending",
            "model_calls": False,
        }
        (directory / "artifact-review.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps({"directory": str(directory), **report}))


if __name__ == "__main__":
    main()
