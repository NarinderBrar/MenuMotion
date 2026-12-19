"""Reviewed ffmpeg pipeline, executed only inside the networkless gVisor image."""

import io
import json
import shutil
import struct
import subprocess
import time
import wave
import zlib
from pathlib import Path
from typing import Any

from menumotion_api.preview_stamp import block, pixels, stamp

from menumotion_agent.adapters.reference import digest
from menumotion_agent.composition import (
    BADGE_HEIGHT,
    FPS,
    MAX_OUTPUT,
    WIDTH,
    Composition,
    captions,
)
from menumotion_specs.models import EvidenceLabel

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
LOUDNESS = "loudnorm=I=-16:TP=-1.5:LRA=11:linear=false"


def badge(label: EvidenceLabel, width: int = WIDTH) -> bytes:
    raw = b"\0" + bytes((15, 23, 42)) * width
    png = (
        b"\x89PNG\r\n\x1a\n"
        + block(b"IHDR", struct.pack("!IIBBBBB", width, 1, 8, 2, 0, 0, 0))
        + block(b"IDAT", zlib.compress(raw, 9))
        + block(b"IEND", b"")
    )
    return stamp(png, label)


def badge_matches(rgb: bytes, label: EvidenceLabel, width: int = WIDTH) -> bool:
    _, _, _, expected = pixels(badge(label, width))
    if len(rgb) != len(expected):
        return False
    # H.264/YUV420 introduces small colour/edge differences. Check background AND lettering.
    background = [i for i, value in enumerate(expected) if value != 255]
    letters = [i for i, value in enumerate(expected) if value == 255]
    return all(
        sum(abs(rgb[i] - expected[i]) for i in indices) / len(indices) < tolerance
        for indices, tolerance in ((background, 12), (letters, 35))
    )


def run(args: list[str], *, timeout: int = 180) -> bytes:
    return subprocess.run(
        args,
        check=True,
        capture_output=True,
        timeout=timeout,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/tmp"},
    ).stdout


def verify_video(path: Path, composition: Composition) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    if not composition.badges:
        return samples
    targets: list[tuple[int, EvidenceLabel]] = []
    offset = 0
    for clip in composition.clips:
        count = round(clip.duration * composition.fps)
        targets.extend(
            (frame, clip.scene.evidence_label)
            for frame in sorted({offset, offset + count // 2, offset + count - 1})
        )
        offset += count
    expression = "+".join(f"eq(n\\,{frame})" for frame, _ in targets)
    raw = run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-threads",
            "1",
            "-i",
            str(path),
            "-vf",
            f"select={expression},crop={composition.width}:{BADGE_HEIGHT}:0:{composition.picture_height}",
            "-vsync",
            "0",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        timeout=600,
    )
    size = composition.width * BADGE_HEIGHT * 3
    if len(raw) != size * len(targets):
        raise ValueError("Encoded evidence sample count differs")
    for index, (frame, label) in enumerate(targets):
        if not badge_matches(raw[index * size : (index + 1) * size], label, composition.width):
            raise ValueError("Encoded evidence badge check failed")
        samples.append({"frame": frame, "label": label, "passed": True})
    probe = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-count_frames",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ],
            timeout=600,  # -count_frames decodes the whole video (up to 480 s)
        )
    )
    video = next(item for item in probe["streams"] if item["codec_type"] == "video")
    if (video["width"], video["height"], int(video["nb_read_frames"])) != (
        composition.width,
        composition.height,
        offset,
    ):
        raise ValueError("Encoded video dimensions or frame count differ")
    if abs(float(probe["format"]["duration"]) - offset / composition.fps) > 0.15:
        raise ValueError("Encoded video duration differs")
    raw = path.read_bytes()
    if not 0 < raw.find(b"moov") < raw.find(b"mdat"):
        raise ValueError("MP4 faststart missing")
    return samples


def compose(inputs: Path, output: Path, composition: Composition) -> dict[str, Any]:
    output.mkdir(exist_ok=True)
    work = output / "work"
    work.mkdir()
    for item in composition.inputs:
        path = inputs / item.name
        if (
            path.is_symlink()
            or path.stat().st_size != item.size_bytes
            or digest(path.read_bytes()) != item.sha256
        ):
            raise ValueError("Composition input identity differs")
    if any(clip.audio_start is not None for clip in composition.clips):
        with wave.open(str(inputs / "voiceover.wav")) as recording:
            length = recording.getnframes() / recording.getframerate()
            if any(
                clip.audio_start is not None and clip.audio_start + clip.duration > length + 1 / FPS
                for clip in composition.clips
            ):
                raise ValueError("Recording is shorter than its timed segments")
    commands = []

    def ffmpeg(args: list[str]) -> None:
        command = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-threads",
            "1",
            "-filter_complex_threads",
            "1",
            *args,
        ]
        commands.append(command)
        run(command)

    for index, clip in enumerate(composition.clips):
        directory = work / str(index)
        directory.mkdir()
        if clip.motion is not None:
            from menumotion_agent.motion_renderer import MotionRenderer, encode_motion

            renderer = MotionRenderer(
                clip.motion,
                composition.width,
                composition.picture_height,
                clip.scene.title,
                {key: inputs / name for key, name in clip.figures.items()},
            )
            footer = (
                renderer.image.open(
                    io.BytesIO(badge(clip.scene.evidence_label, composition.width))
                ).convert("RGB")
                if composition.badges
                else None
            )
            encode_motion(
                work / f"clip-{index}.mp4",
                renderer,
                clip.duration,
                composition.fps,
                footer,
                composition.badges
                and (composition.recording_provenance or "").startswith("AI voice"),
            )
            continue
        for frame, name in enumerate(clip.frames):
            # Links target only validated files in the read-only input mount.
            (directory / f"{frame:06}.png").symlink_to((inputs / name).resolve())
        label = directory / "badge.png"
        if composition.badges:
            label.write_bytes(badge(clip.scene.evidence_label, composition.width))
        filters = (
            f"[0:v]scale={composition.width}:{composition.picture_height},setsar=1,fps={composition.fps},"
            f"tpad=stop_mode=clone:stop_duration=180,pad={composition.width}:{composition.height}:0:0:color=0x0f172a"
        )
        for number, overlay in enumerate(clip.scene.overlays):
            text = directory / f"overlay-{number}.txt"
            text.write_text(" | ".join(overlay.items), encoding="utf-8")
            # textfile + expansion=none prevents ffmpeg expression or filter injection.
            filters += (
                f",drawtext=fontfile={FONT}:textfile={text}:expansion=none:"
                "fontsize=18:fontcolor=white:box=1:boxcolor=black@0.8:"
                f"x=12:y={12 + number * 26}:enable='gte(t,{overlay.at:.6f})'"
            )
        if composition.badges and (composition.recording_provenance or "").startswith("AI voice"):
            # Owner decision 2026-11-12: a video narrated by text-to-speech says so.
            # Top right of the picture; the evidence strip below is checked pixel-exact.
            filters += (
                f",drawtext=fontfile={FONT}:text='AI voice':expansion=none:"
                "fontsize=16:fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=4:"
                "x=w-tw-14:y=12"
            )
        badge_input: list[str] = []
        if composition.badges:
            filters += f"[plate];[plate][1:v]overlay=0:{composition.picture_height}:shortest=1"
            badge_input = ["-loop", "1", "-i", str(label)]
        ffmpeg(
            [
                "-framerate",
                str(len(clip.frames) / clip.duration if clip.stretch else clip.fps),
                "-i",
                str(directory / "%06d.png"),
                *badge_input,
                "-filter_complex",
                filters,
                "-frames:v",
                str(round(clip.duration * composition.fps)),
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-preset",
                "veryfast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-map_metadata",
                "-1",
                "-fflags",
                "+bitexact",
                "-flags:v",
                "+bitexact",
                str(work / f"clip-{index}.mp4"),
            ]
        )
    playlist = work / "clips.txt"
    playlist.write_text("".join(f"file 'clip-{i}.mp4'\n" for i in range(len(composition.clips))))
    video = output / "video.mp4"
    args = ["-f", "concat", "-safe", "1", "-i", str(playlist)]
    if any(clip.audio_start is not None for clip in composition.clips):
        args += ["-i", str(inputs / "voiceover.wav")]
        audio_filters = []
        for i, clip in enumerate(composition.clips):
            if clip.audio_start is None:
                audio_filters.append(
                    f"anullsrc=r=48000:cl=mono,atrim=duration={clip.duration:.6f}[a{i}]"
                )
            else:
                audio_filters.append(
                    f"[1:a]atrim=start={clip.audio_start:.6f}:duration={clip.duration:.6f},"
                    "asetpts=PTS-STARTPTS,aresample=48000,apad,"
                    f"atrim=duration={clip.duration:.6f}[a{i}]"
                )
        audio_filters.append(
            "".join(f"[a{i}]" for i in range(len(composition.clips)))
            + f"concat=n={len(composition.clips)}:v=0:a=1,{LOUDNESS}[audio]"
        )
        args += [
            "-filter_complex",
            ";".join(audio_filters),
            "-map",
            "0:v:0",
            "-map",
            "[audio]",
            "-c:a",
            "aac",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-b:a",
            "128k",
        ]
    else:
        args += ["-an"]
    ffmpeg(
        [
            *args,
            "-c:v",
            "copy",
            "-map_metadata",
            "-1",
            "-movflags",
            "+faststart",
            "-t",
            f"{sum(c.duration for c in composition.clips):.6f}",
            str(video),
        ]
    )
    if video.stat().st_size > MAX_OUTPUT:
        raise ValueError("Composed MP4 exceeds output limit")
    samples = verify_video(video, composition)
    (output / "captions.vtt").write_text(captions(composition), encoding="utf-8")
    report = {
        "version": composition.version,
        "runtime": composition.runtime,
        "tool_versions": {
            tool: run([tool, "-version"]).decode().splitlines()[0] for tool in ("ffmpeg", "ffprobe")
        },
        "commands": commands,
        "badge_samples": samples,
        "duration_s": sum(c.duration for c in composition.clips),
        "output": {
            "width": composition.width,
            "height": composition.height,
            "fps": composition.fps,
        },
        "issues": [issue.model_dump(mode="json") for issue in composition.issues],
        "captions": "WebVTT sidecar",
        "inputs": [item.model_dump() for item in composition.inputs],
        "recording_provenance": composition.recording_provenance,
        "timeline": [
            {
                "scene_id": clip.scene.id,
                "duration_s": clip.duration,
                "audio_start_s": clip.audio_start,
                "narration": clip.scene.narration.text,
                "renderer": "motion"
                if clip.motion
                else "canonical_chart"
                if clip.stretch
                else "plate",
            }
            for clip in composition.clips
        ],
        "loudness": LOUDNESS,
    }
    (output / "composition.json").write_text(json.dumps(report))
    shutil.rmtree(work)
    return report


def main() -> None:
    output = Path("/output")
    files = output / "files"
    files.mkdir()
    try:
        request = Composition.model_validate_json(Path("/input/request.json").read_bytes())
        compose(Path("/input"), files, request)
        entries = []
        for name in ("video.mp4", "captions.vtt", "composition.json"):
            path = files / name
            sha = digest(path.read_bytes())
            entries.append({"path": name, "sha256": sha, "size_bytes": path.stat().st_size})
            path.rename(files / sha[7:])
        status = {"status": "accepted", "files": entries}
    except Exception as error:
        # A short diagnostic only; the host still treats it as untrusted text.
        status = {"status": "rejected", "error": f"{type(error).__name__}: {error}"[:300]}
    (output / "result.json").write_text(json.dumps(status))
    while not (output / "host_ack").exists():
        time.sleep(0.1)


if __name__ == "__main__":
    main()
