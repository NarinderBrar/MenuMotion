"""AI voice results are checked before production may use them (no TTS runs here)."""

import io
import wave

import pytest
from menumotion_agent.composition import Segment, timing
from menumotion_api.ai_voice import check_report, check_wav, narration_lines
from menumotion_pipeline.queue import JobConflict
from test_composition import scene

LINES = [
    {"scene_id": "s1", "start": 0.0, "end": 8.0, "text": "First scene."},
    {"scene_id": "s2", "start": 8.0, "end": 11.0, "text": "Second scene."},
]


def wav(seconds: float, rate: int = 24000, channels: int = 1) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\0\0" * channels * int(seconds * rate))
    return buffer.getvalue()


def test_wav_must_be_mono_24k_and_cover_the_timeline() -> None:
    assert check_wav(wav(11.0), 11.0) == pytest.approx(11.0)
    with pytest.raises(JobConflict):
        check_wav(wav(9.0), 11.0)
    with pytest.raises(JobConflict):
        check_wav(wav(11.0, channels=2), 11.0)
    with pytest.raises(JobConflict):
        check_wav(b"not audio", 11.0)


def test_segments_must_match_narration_and_stay_inside_their_scene() -> None:
    ok = {"segments": [{"start": 0.0, "end": 4.4, "text": "First scene."}]}
    assert check_report(ok, LINES) == [{"start": 0.0, "end": 4.4, "text": "First scene."}]
    with pytest.raises(JobConflict):
        check_report({"segments": [{"start": 0.0, "end": 4.4, "text": "Other words."}]}, LINES)
    with pytest.raises(JobConflict):
        check_report({"segments": [{"start": 8.0, "end": 12.0, "text": "Second scene."}]}, LINES)


def test_lines_come_from_scene_narration_and_skip_empty_text() -> None:
    document = {
        "storyboard": {
            "scenes": [
                {"id": "s1", "narration": {"start": 0, "end": 5, "text": "Hello."}},
                {"id": "s2", "narration": {"start": 5, "end": 9, "text": "  "}},
            ]
        }
    }
    assert narration_lines(document) == [
        {"scene_id": "s1", "start": 0.0, "end": 5.0, "text": "Hello."}
    ]


def test_ai_voice_voices_a_scripted_scene_for_its_planned_time() -> None:
    planned = scene("script", "First scene.")
    start = planned.narration.start
    voiced = timing(planned, [Segment(start=start, end=start + 3, text="First scene.")])
    assert voiced[1] == start
    assert voiced[0] == timing(planned, [])[0]
