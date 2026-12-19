"""Voice-driven scene timing (rich video plan A); no TTS runs here."""

import ast
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from menumotion_api import voice_timeline
from menumotion_api.ai_voice import check_natural_report, voice_matches
from menumotion_api.planner.contracts import MAX_VIDEO_SECONDS
from menumotion_api.voice_timeline import (
    FRAME_RATE,
    draft_timeline,
    natural_layout,
    natural_lines,
    retimed,
    scene_frames,
)
from menumotion_pipeline.queue import JobConflict

SANDBOX = Path(__file__).parents[1] / "infra" / "tts" / "tts_sandbox.py"
LINES: list[dict[str, Any]] = [
    {"scene_id": "s1", "text": "Opening words.", "planned_s": 15.0},
    {"scene_id": "s2", "text": "", "planned_s": 6.0},
    {"scene_id": "s3", "text": "Closing words.", "planned_s": 30.0},
]
SPEECH = {"s1": 13.5, "s3": 21.234}


def document(timeline: list[tuple[float, float]], texts: list[str]) -> dict[str, Any]:
    return {
        "storyboard": {
            "scenes": [
                {"id": f"s{i + 1}", "narration": {"start": a, "end": b, "text": t}}
                for i, ((a, b), t) in enumerate(zip(timeline, texts, strict=True))
            ]
        }
    }


def report_for(lines: list[dict[str, Any]], speech: dict[str, float]) -> dict[str, Any]:
    timeline = natural_layout(lines, speech)
    starts = {item["scene_id"]: item["start"] for item in timeline}
    return {
        "timeline": timeline,
        "segments": [
            {
                "scene_id": line["scene_id"],
                "start": starts[line["scene_id"]],
                "end": starts[line["scene_id"]] + speech[line["scene_id"]],
                "speech_s": speech[line["scene_id"]],
                "text": line["text"].strip(),
            }
            for line in lines
            if line["text"].strip()
        ],
    }


def test_scene_lasts_its_speech_plus_a_pause_on_whole_frames() -> None:
    timeline = natural_layout(LINES, SPEECH)
    assert [item["scene_id"] for item in timeline] == ["s1", "s2", "s3"]
    # Contiguous from zero, every boundary a whole preview frame.
    assert timeline[0]["start"] == 0.0
    for previous, item in zip(timeline, timeline[1:], strict=False):
        assert item["start"] == previous["end"]
    for item in timeline:
        assert round(item["end"] * FRAME_RATE, 6).is_integer()
    s1, s2, s3 = (item["end"] - item["start"] for item in timeline)
    assert s1 == pytest.approx(14.3, abs=1 / FRAME_RATE)  # 13.5 s speech + 0.8 s pause
    assert s2 == pytest.approx(6.0)  # a silent scene keeps its planned hold
    assert 21.234 + 0.8 <= s3 < 21.234 + 0.8 + 1 / FRAME_RATE  # never shorter than speech


def test_new_voice_jobs_preserve_planned_holds_and_only_extend_for_speech() -> None:
    timeline = natural_layout(LINES, SPEECH, preserve_planned=True)
    assert [s["end"] - s["start"] for s in timeline] == [15, 6, 30]
    assert timeline[-1]["end"] == 51
    extended = natural_layout(LINES, {"s1": 20, "s3": 21.234}, preserve_planned=True)
    assert extended[0]["end"] == pytest.approx(20.8)
    assert extended[-1]["end"] > 51  # no speeding up or cutting speech to hide the overrun


def test_new_policy_rejects_legacy_shortening_and_validates_the_preserved_layout() -> None:
    old = report_for(LINES, SPEECH)
    with pytest.raises(JobConflict, match="differs"):
        check_natural_report(old, LINES, preserve_planned=True)
    current = report_for(LINES, SPEECH)
    current["timeline"] = natural_layout(LINES, SPEECH, preserve_planned=True)
    starts = {s["scene_id"]: s["start"] for s in current["timeline"]}
    for segment in current["segments"]:
        segment["start"] = starts[segment["scene_id"]]
        segment["end"] = segment["start"] + segment["speech_s"]
    assert check_natural_report(current, LINES, preserve_planned=True)[0] == current["timeline"]
    # Historical job specs have no policy marker and retain their original validation.
    assert check_natural_report(old, LINES)[0] == old["timeline"]


def test_short_scenes_get_a_minimum_and_limits_are_enforced() -> None:
    assert scene_frames(1.0, 0.0, True) == 4 * FRAME_RATE
    with pytest.raises(ValueError, match="at most 60 s"):
        natural_layout([{"scene_id": "s1", "text": "x", "planned_s": 1}], {"s1": 59.5})
    many = [{"scene_id": f"s{i}", "text": "x", "planned_s": 1} for i in range(10)]
    with pytest.raises(ValueError, match="limit is 480 s"):
        natural_layout(many, {f"s{i}": 50.0 for i in range(10)})


def test_lines_are_timing_free_and_retiming_moves_every_scene() -> None:
    doc = document([(0, 15), (15, 21), (21, 51)], [LINES[0]["text"], "", LINES[2]["text"]])
    assert natural_lines(doc) == LINES
    timeline = natural_layout(LINES, SPEECH)
    moved = retimed(doc, timeline)
    assert draft_timeline(moved) == timeline
    assert [s["narration"]["text"] for s in moved["storyboard"]["scenes"]] == [
        s["narration"]["text"] for s in doc["storyboard"]["scenes"]
    ]
    assert draft_timeline(doc) != timeline  # the input is not mutated


def test_natural_report_must_match_the_recomputed_layout() -> None:
    report = report_for(LINES, SPEECH)
    timeline, segments = check_natural_report(report, LINES)
    assert timeline == report["timeline"]
    assert [s["text"] for s in segments] == ["Opening words.", "Closing words."]
    for bad in (
        {**report, "timeline": [{**report["timeline"][0], "end": 99.0}, *report["timeline"][1:]]},
        {**report, "segments": report["segments"][:1]},
        {
            **report,
            "segments": [{**report["segments"][0], "text": "Edited."}, report["segments"][1]],
        },
        {**report, "segments": [{**report["segments"][0], "start": 1.0}, report["segments"][1]]},
    ):
        with pytest.raises(JobConflict):
            check_natural_report(bad, LINES)


def test_voice_matches_words_and_voiced_timing() -> None:
    report = report_for(LINES, SPEECH)
    spec = {"voice": "af_heart", "layout": "natural", "lines": LINES}
    texts = [LINES[0]["text"], "", LINES[2]["text"]]
    planned = document([(0, 15), (15, 21), (21, 51)], texts)
    voiced = retimed(planned, report["timeline"])
    assert not voice_matches(spec, report, planned)  # draft not retimed yet
    assert voice_matches(spec, report, voiced)
    assert not voice_matches(spec, None, voiced)  # still running
    edited = document([(0, 15), (15, 21), (21, 51)], ["Other words.", "", texts[2]])
    assert not voice_matches(spec, report, retimed(edited, report["timeline"]))
    legacy = {"voice": "af_heart", "lines": [{"scene_id": "s1", "start": 0.0, "end": 15.0}]}
    assert not voice_matches(legacy, None, planned)


def test_tts_sandbox_mirrors_the_timing_rule() -> None:
    source = SANDBOX.read_text()
    for name in ("TAIL_S", "MIN_SCENE_S", "MAX_SCENE_S", "FRAME_RATE"):
        match = re.search(rf"^{name} = ([0-9.]+)", source, re.M)
        assert match and float(match[1]) == float(getattr(voice_timeline, name)), name
    max_video = re.search(r"^MAX_VIDEO_SECONDS = ([0-9.]+)", source, re.M)
    assert max_video and float(max_video[1]) == MAX_VIDEO_SECONDS

    def body(text: str) -> str:
        tree = ast.parse(text)
        node = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "scene_frames"
        )
        node.body = [b for b in node.body if not isinstance(b, ast.Expr)]  # drop docstring
        return ast.dump(node.body[0]) + "".join(ast.dump(b) for b in node.body[1:])

    assert body(source) == body(Path(voice_timeline.__file__).read_text())


class FakeConn:
    def __init__(self, status: str) -> None:
        self.status = status
        self.events: list[Any] = []

    def execute(self, sql: str, params: Any = None) -> "FakeConn":
        if sql.startswith("INSERT INTO project_events"):
            self.events.append(params)
        self.last = sql
        return self

    def fetchone(self) -> dict[str, Any]:
        return {"status": self.status, "is_fixture": True}


@pytest.mark.parametrize(
    ("status", "stale", "text", "saved"),
    [
        ("storyboard_review", False, None, True),
        ("final_review", False, None, False),  # frozen: never retimed
        ("storyboard_review", True, None, False),  # stale draft
        ("storyboard_review", False, "Edited words.", False),  # words changed
    ],
)
def test_retime_draft_only_moves_a_current_matching_draft(
    monkeypatch: pytest.MonkeyPatch, status: str, stale: bool, text: str | None, saved: bool
) -> None:
    from menumotion_api import ai_voice

    texts = [text or LINES[0]["text"], "", LINES[2]["text"]]
    doc = {
        **document([(0, 15), (15, 21), (21, 51)], texts),
        "revision": 2,
        "parent_hash": None,
    }
    writes: list[tuple[int, int, dict[str, Any]]] = []
    monkeypatch.setattr(ai_voice, "revision", lambda conn, pid: {"revision": 1})
    monkeypatch.setattr(
        ai_voice,
        "draft",
        lambda conn, pid, head: {"version": 4, "stale": stale, "document": doc},
    )
    monkeypatch.setattr(ai_voice, "sealed_document", lambda value, number, parent: value)
    monkeypatch.setattr(ai_voice, "checked_document", lambda value, synthetic: value)
    monkeypatch.setattr(
        ai_voice,
        "save_draft",
        lambda conn, pid, version, base, value: writes.append((version, base, value)),
    )
    timeline = natural_layout(LINES, SPEECH)
    conn = FakeConn(status)
    assert ai_voice.retime_draft(conn, uuid4(), LINES, timeline) is saved
    if saved:
        ((version, base, value),) = writes
        assert (version, base) == (5, 1)
        assert draft_timeline(value) == timeline
        assert conn.events
    else:
        assert not writes and not conn.events
