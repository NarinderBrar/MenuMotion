"""Kokoro text-to-speech sandbox (plan: AI voice, owner decision 2026-11-12).

Runs with no network inside gVisor. Reads /input/request.json:
  {"voice": "af_heart", "lines": [{"scene_id", "start", "end", "text"}, ...]}
Writes voice.wav (mono 16-bit PCM, 24 kHz) covering the whole timeline, with each
scene's speech starting at that scene's start and silence elsewhere, plus voice.json
(segments, warnings, tool versions). Speech that would overrun its scene is sped up
to at most 1.3x; if it still does not fit, a warning names the scene.

With "layout": "natural" (rich video plan A) lines are {"scene_id", "text", "planned_s"}
for every scene in order. Speech is never sped up or cut: each scene lasts its speech
plus a pause and scenes are laid end to end. The constants and rounding below mirror
services/api/src/menumotion_api/voice_timeline.py, which re-derives the layout and accepts
only an exact match.
"""

import hashlib
import json
import math
import time
import wave
from importlib.metadata import version
from pathlib import Path

import numpy as np
from kokoro_onnx import Kokoro

MODEL = "/models/kokoro-v1.0.onnx"
VOICES = "/models/voices-v1.0.bin"
MAX_SPEED = 1.3
RATE = 24000
# Mirrors menumotion_api.voice_timeline.
TAIL_S = 0.8
MIN_SCENE_S = 4.0
MAX_SCENE_S = 60.0
MAX_VIDEO_SECONDS = 480.0
FRAME_RATE = 15


def digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def scene_frames(
    speech_s: float, planned_s: float, has_text: bool, preserve_planned: bool = False
) -> int:
    wanted = speech_s + TAIL_S if has_text else planned_s
    if preserve_planned:
        wanted = max(wanted, planned_s)
    frames = math.ceil(round(wanted * FRAME_RATE, 6))
    return max(frames, round(MIN_SCENE_S * FRAME_RATE))


def natural(
    kokoro: Kokoro, voice: str, lines: list, preserve_planned: bool = False
) -> tuple[np.ndarray, dict]:
    spoken = {}
    for line in lines:
        text = line["text"].strip()
        if text:
            samples, rate = kokoro.create(text, voice=voice, speed=1.0, lang="en-us")
            assert rate == RATE
            spoken[line["scene_id"]] = (samples, round(len(samples) / RATE, 3))
    timeline, segments, cursor = [], [], 0
    for line in lines:
        scene_id, text = line["scene_id"], line["text"].strip()
        speech = spoken[scene_id][1] if scene_id in spoken else 0.0
        frames = scene_frames(speech, float(line["planned_s"]), bool(text), preserve_planned)
        if frames > MAX_SCENE_S * FRAME_RATE:
            raise ValueError("Scene exceeds the per-scene limit")
        start, end = cursor / FRAME_RATE, (cursor + frames) / FRAME_RATE
        timeline.append({"scene_id": scene_id, "start": start, "end": end})
        if text:
            segments.append(
                {
                    "scene_id": scene_id,
                    "start": start,
                    "end": start + speech,
                    "speech_s": speech,
                    "text": text,
                    "speed": 1.0,
                }
            )
        cursor += frames
    if cursor > MAX_VIDEO_SECONDS * FRAME_RATE:
        raise ValueError("Narration exceeds the video length limit")
    total = cursor / FRAME_RATE
    track = np.zeros(int(round(total * RATE)), dtype=np.float32)
    for item in timeline:
        if item["scene_id"] in spoken:
            samples = spoken[item["scene_id"]][0]
            first = int(round(item["start"] * RATE))
            track[first : first + len(samples)] = samples[: len(track) - first]
    return track, {
        "duration_s": round(total, 3),
        "segments": segments,
        "timeline": timeline,
        "warnings": [],
        "layout": "natural",
    }


def write_wav(track: np.ndarray, out: Path) -> None:
    pcm = (np.clip(track, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(out / "voice.wav"), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm.tobytes())


def tool_versions() -> dict:
    return {
        "kokoro_onnx": version("kokoro-onnx"),
        "onnxruntime": version("onnxruntime"),
        "model": "kokoro-v1.0.onnx",
    }


def synthesize(request: dict, out: Path) -> None:
    kokoro = Kokoro(MODEL, VOICES)
    voice = request["voice"]
    if voice not in kokoro.get_voices():
        raise ValueError("Unknown voice")
    lines = request["lines"]
    if request.get("layout") == "natural":
        track, report = natural(
            kokoro, voice, lines, request.get("timing_policy") == "planned-holds-v1"
        )
        write_wav(track, out)
        (out / "voice.json").write_text(
            json.dumps({"voice": voice, **report, "tool_versions": tool_versions()})
        )
        return
    total = max(float(line["end"]) for line in lines)
    track = np.zeros(int(round(total * RATE)) + RATE, dtype=np.float32)
    segments, warnings = [], []
    for line in lines:
        start, end, text = float(line["start"]), float(line["end"]), line["text"].strip()
        slot = end - start
        if not text or slot <= 0:
            continue
        samples, rate = kokoro.create(text, voice=voice, speed=1.0, lang="en-us")
        assert rate == RATE
        speed = 1.0
        if len(samples) / RATE > slot * 0.98:
            speed = min(MAX_SPEED, (len(samples) / RATE) / (slot * 0.95))
            samples, _ = kokoro.create(text, voice=voice, speed=speed, lang="en-us")
        length = len(samples) / RATE
        if length > slot:
            warnings.append(
                {
                    "scene_id": line["scene_id"],
                    "message": f"Narration needs {length:.1f} s but the scene lasts {slot:.1f} s; "
                    "shorten the text or lengthen the scene.",
                }
            )
            samples = samples[: int(slot * RATE)]
            length = slot
        first = int(round(start * RATE))
        track[first : first + len(samples)] = samples
        segments.append(
            {
                "start": round(start, 3),
                "end": round(start + length, 3),
                "text": text,
                "speed": round(speed, 3),
            }
        )
    track = track[: int(round(total * RATE))]
    pcm = (np.clip(track, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(out / "voice.wav"), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm.tobytes())
    report = {
        "voice": voice,
        "duration_s": round(total, 3),
        "segments": segments,
        "warnings": warnings,
        "tool_versions": {
            "kokoro_onnx": version("kokoro-onnx"),
            "onnxruntime": version("onnxruntime"),
            "model": "kokoro-v1.0.onnx",
        },
    }
    (out / "voice.json").write_text(json.dumps(report))


def main() -> None:
    output = Path("/output")
    files = output / "files"
    files.mkdir()
    try:
        request = json.loads(Path("/input/request.json").read_text())
        synthesize(request, files)
        entries = []
        for name in ("voice.wav", "voice.json"):
            path = files / name
            sha = digest(path.read_bytes())
            entries.append({"path": name, "sha256": sha, "size_bytes": path.stat().st_size})
            path.rename(files / sha[7:])
        status = {"status": "accepted", "files": entries}
    except Exception as error:  # the host sees only accepted / rejected
        status = {"status": "rejected", "error_type": type(error).__name__}
    (output / "result.json").write_text(json.dumps(status))
    while not (output / "host_ack").exists():
        time.sleep(0.1)


if __name__ == "__main__":
    main()
