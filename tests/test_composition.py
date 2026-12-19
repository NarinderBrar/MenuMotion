"""Offline T10 timing, caption safety, badge pixels and completion rejection."""

import base64
import json
import shutil
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from menumotion_agent.adapters.reference import ReferenceAdapter, digest
from menumotion_agent.adapters.sdk import Chunk
from menumotion_agent.compose_sandbox import badge, badge_matches, compose
from menumotion_agent.composition import (
    Clip,
    Composition,
    Input,
    Segment,
    captions,
    timestamp,
    timing,
)
from menumotion_api.compose import ComposeRequest, validate_outputs
from menumotion_api.preview_stamp import pixels
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_pipeline.queue import JobConflict
from pydantic import ValidationError
from scripts.check_local_revisions import fixture_document

from menumotion_specs.models import EvidenceLabel, SceneSpec


def scene(source: str = "voiceover", text: str = "A recorded sentence.") -> SceneSpec:
    raw = fixture_document(uuid4())
    raw["storyboard"]["scenes"] = [raw["storyboard"]["scenes"][0]]
    item = raw["storyboard"]["scenes"][0]
    item["narration"] = {"source": source, "start": 0, "end": 10, "text": text}
    return checked_document(sealed_document(raw, 1, None)).storyboard.scenes[0]


def request(item: SceneSpec | None = None) -> Composition:
    item = item or scene("silent")
    return Composition(
        clips=[Clip(scene=item, frames=["plate-0-0.png"], fps=15, duration=10)],
        inputs=[Input(name="plate-0-0.png", sha256="sha256:" + "a" * 64, size_bytes=1)],
    )


def test_full_duration_frame_inputs_have_a_bounded_two_gib_budget() -> None:
    item = scene("silent")

    def payload(count: int) -> Composition:
        names = [f"plate-0-{i}.png" for i in range(count)]
        return Composition(
            clips=[Clip(scene=item, frames=names, fps=30, duration=count / 30)],
            inputs=[
                Input(name=name, sha256="sha256:" + "a" * 64, size_bytes=2 * 1024 * 1024)
                for name in names
            ],
            profile="final",
        )

    assert len(payload(1024).inputs) == 1024
    with pytest.raises(ValidationError, match="2 GiB"):
        payload(1025)


def test_t10_reference_timing_and_wording_probe() -> None:
    reference = json.loads(
        Path("evals/fixtures/janus-feedback-voiceover/reference.json").read_text()
    )
    expected = json.loads(Path("evals/variants/janus-feedback/T10.json").read_text())["expected"]
    recording = Path("evals/fixtures/janus-feedback-voiceover/voiceover.wav").read_bytes()
    assert (
        digest(recording) == "sha256:" + reference["sha256"] == "sha256:" + expected["audio_sha256"]
    )
    assert reference["provenance"] == expected["provenance"]
    segments = [
        Segment(start=s["start_s"], end=s["end_s"], text=s["text"]) for s in reference["segments"]
    ]
    duration = 0.0
    for segment in segments:
        item = scene().model_copy(
            update={
                "narration": scene().narration.model_copy(
                    update={"start": segment.start, "end": segment.end + 3, "text": segment.text}
                )
            }
        )
        seconds, audio_start, issues = timing(item, segments)
        assert seconds == segment.end - segment.start
        assert audio_start == segment.start
        assert issues == []
        duration += seconds
        changed = item.model_copy(
            update={
                "narration": item.narration.model_copy(
                    update={"text": expected["edited_text_probe"]}
                )
            }
        )
        warning = timing(changed, segments)[2][0]
        assert warning.code == "narration_recording_mismatch" and warning.severity == "warning"
    assert duration == expected["duration_s"] == 125


def test_voiceover_missing_segment_and_punctuation() -> None:
    with pytest.raises(ValueError, match="segment"):
        timing(scene(), [])
    assert not timing(
        scene(text="A recorded sentence!"), [Segment(start=0, end=4, text="A recorded sentence.")]
    )[2]


def test_script_and_silent_timing() -> None:
    # A silent scene lasts its planned time, never a words-per-minute guess.
    assert timing(scene("script", "one two three four five"), [])[:2] == (10, None)
    assert timing(scene("script", ""), [])[:2] == (10, None)
    assert timing(scene("silent", "caption words"), [])[:2] == (10, None)
    assert timing(scene("script", "one"), [])[0] == 10


def test_vtt_escapes_text_and_uses_composed_timeline() -> None:
    first = scene("silent", "<b>words</b>\n\n00:00 --> bad & more")
    value = request(first)
    value = value.model_copy(update={"clips": [*value.clips, *value.clips]})
    vtt = captions(value)
    assert vtt.startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:10.000\n")
    assert "2\n00:00:10.000 --> 00:00:20.000" in vtt
    assert "&lt;b&gt;" in vtt and "--&gt;" in vtt and "&amp;" in vtt
    assert "\n\n00:00" not in vtt
    assert timestamp(3661.125) == "01:01:01.125"


@pytest.mark.parametrize(
    "label", ["recorded_data", "model_output", "illustration", "ai_illustration"]
)
def test_badge_pixels_and_corruption(label: EvidenceLabel) -> None:
    png = badge(label)
    width, height, channels, raw = pixels(png)
    assert (width, height, channels) == (640, 34, 3)
    assert png == badge(label)
    assert badge_matches(bytes(raw), label)
    assert not badge_matches(bytes((15, 23, 42)) * width * height, label)
    assert not badge_matches(bytes(len(raw)), label)
    assert not badge_matches(bytes(raw[:-1]), label)
    for other in ("recorded_data", "model_output", "illustration", "ai_illustration"):
        if other != label:
            assert not badge_matches(bytes(raw), other)


def test_rejects_unvalidated_label_and_unsafe_inputs() -> None:
    with pytest.raises(KeyError):
        badge("user supplied badge")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        Input(name="../secret", sha256="sha256:" + "a" * 64, size_bytes=1)
    with pytest.raises(ValidationError, match="runtime differs"):
        Composition(**{**request().model_dump(), "runtime": "old"})
    with pytest.raises(ValidationError, match="input set"):
        Composition(
            clips=request().clips,
            inputs=[Input(name="voiceover.wav", sha256="sha256:" + "b" * 64, size_bytes=2)],
        )
    assert (
        ComposeRequest.model_validate(
            {"draft_version": 0, "plates": {}, "voiceover_artifact_id": str(uuid4())}
        ).voiceover_artifact_id
        is not None
    )


def envelope(value: Composition) -> dict[str, str]:
    report = {
        "duration_s": 10,
        "tool_versions": {"ffmpeg": "fixture ffmpeg"},
        "badge_samples": [
            {"frame": frame, "label": value.clips[0].scene.evidence_label, "passed": True}
            for frame in (0, 75, 149)
        ],
    }
    return {
        name: base64.b64encode(raw).decode()
        for name, raw in {
            "video.mp4": b"\0\0\0\x18ftypisommoovmdat",
            "captions.vtt": captions(value).encode(),
            "composition.json": json.dumps(report).encode(),
        }.items()
    }


def test_completion_checks_captions_faststart_and_badge_report() -> None:
    value = request()
    good = envelope(value)
    assert validate_outputs(json.dumps(good).encode(), value)[1]["duration_s"] == 10
    for name in good:
        bad = {**good, name: base64.b64encode(b"broken").decode()}
        with pytest.raises(JobConflict):
            validate_outputs(json.dumps(bad).encode(), value)
    bad = dict(good)
    report = json.loads(base64.b64decode(bad["composition.json"]))
    report["badge_samples"].pop()
    bad["composition.json"] = base64.b64encode(json.dumps(report).encode()).decode()
    with pytest.raises(JobConflict):
        validate_outputs(json.dumps(bad).encode(), value)


@pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg is installed in composition image"
)
def test_real_ffmpeg_silent_with_overlay(tmp_path: Path) -> None:
    from menumotion_api.render_jobs import reference_spec

    inputs, output = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    plates = tmp_path / "plates"
    plates.mkdir()
    spec = reference_spec().model_copy(update={"resolution": [320, 180], "quality": "preview"})
    result = ReferenceAdapter().render(
        Chunk(spec=spec, start_frame=0, end_frame=1), inputs, plates, lambda _: None
    )
    raw = (plates / result.files[0].path).read_bytes()
    (inputs / "plate-0-0.png").write_bytes(raw)
    item = scene("silent").model_copy(
        update={"overlays": [{"kind": "text", "items": ["%{unsafe} : ' , ; [x]"], "at": 0}]}
    )
    # Revalidate overlay dicts and keep a non-integer frame boundary case.
    item = SceneSpec.model_validate(item.model_dump())
    value = Composition(
        clips=[Clip(scene=item, frames=["plate-0-0.png"], fps=15, duration=1.2)],
        inputs=[Input(name="plate-0-0.png", sha256=digest(raw), size_bytes=len(raw))],
    )
    report = compose(inputs, output, value)
    assert report["duration_s"] == 1.2
    assert len(report["badge_samples"]) == 3
    assert (output / "captions.vtt").read_text() == captions(value)


def test_audio_and_overlay_arguments_are_bound_and_badge_is_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise the actual command builder without requiring a host ffmpeg binary."""
    import wave
    from unittest.mock import Mock

    from menumotion_agent import compose_sandbox

    from menumotion_specs.models import Overlay

    inputs, output = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    plate = badge("illustration")
    (inputs / "plate-0-0.png").write_bytes(plate)
    with wave.open(str(inputs / "voiceover.wav"), "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\0\0" * 80000)
    audio = (inputs / "voiceover.wav").read_bytes()
    item = scene().model_copy(
        update={"overlays": [Overlay(kind="text", items=["%{metadata:secret},[x];'"], at=0)]}
    )
    value = Composition(
        clips=[Clip(scene=item, frames=["plate-0-0.png"], fps=15, duration=2, audio_start=3)],
        inputs=[
            Input(name="plate-0-0.png", sha256=digest(plate), size_bytes=len(plate)),
            Input(name="voiceover.wav", sha256=digest(audio), size_bytes=len(audio)),
        ],
    )
    commands = []

    def fake_run(args: list[str], **kwargs: object) -> bytes:
        commands.append(args)
        if "-version" in args:
            return b"fixture tool version\n"
        Path(args[-1]).write_bytes(b"fixture mp4")
        return b""

    monkeypatch.setattr(compose_sandbox, "run", fake_run)
    monkeypatch.setattr(compose_sandbox, "verify_video", Mock(return_value=[]))
    report = compose(inputs, output, value)
    filters = commands[0][commands[0].index("-filter_complex") + 1]
    assert filters.index("drawtext") < filters.index("overlay=0:360")
    assert "expansion=none" in filters
    assert "%{metadata" not in filters
    final = commands[1]
    audio_filter = final[final.index("-filter_complex") + 1]
    assert "atrim=start=3.000000:duration=2.000000" in audio_filter
    assert "loudnorm=I=-16:TP=-1.5:LRA=11:linear=false" in audio_filter
    assert "{" not in audio_filter
    assert final[final.index("-movflags") + 1] == "+faststart"
    assert final[final.index("-ar") + 1] == "48000"
    assert report["inputs"][1]["sha256"] == digest(audio)


@pytest.mark.parametrize("fault", [None, "stale", "gap", "still"])
def test_plate_binding_repeats_identical_cached_frames_and_rejects_stale(
    fault: str | None,
) -> None:
    from unittest.mock import Mock

    from menumotion_api.compose import build_composition
    from menumotion_api.render_jobs import reference_spec

    from menumotion_specs.models import Timing

    document = fixture_document(uuid4())
    document["storyboard"]["scenes"] = [document["storyboard"]["scenes"][0]]
    document["storyboard"]["scenes"][0]["narration"]["source"] = "silent"
    project = checked_document(sealed_document(document, 1, None))
    item = project.storyboard.scenes[0]
    spec = reference_spec().model_copy(
        update={
            "quality": "still" if fault == "still" else "preview",
            "timing": Timing(fps=15, frames=2),
        }
    )
    from menumotion_specs.models import RenderSpec

    spec = RenderSpec.model_validate(spec.model_dump())
    chunk = Chunk(spec=spec, start_frame=1 if fault == "gap" else 0, end_frame=2)
    artifact_id, sha = str(uuid4()), "sha256:" + "b" * 64
    stored = {
        "artifact_ids": [artifact_id],
        "render": {"files": [{"sha256": sha}, {"sha256": sha}]},
    }
    conn = Mock()
    conn.execute.side_effect = [
        Mock(fetchone=Mock(return_value=None)),  # No duration resolution.
        Mock(fetchone=Mock(return_value=None)),  # No historical intake target.
        Mock(fetchone=Mock(return_value={"result": stored})),
        Mock(
            fetchone=Mock(
                return_value={
                    "spec": {
                        "chunk": chunk.model_dump(mode="json"),
                        "scene_content_hash": "old" if fault == "stale" else item.content_hash,
                    }
                }
            )
        ),
        Mock(fetchone=Mock(return_value={"id": artifact_id, "sha256": sha, "size_bytes": 40})),
        Mock(fetchone=Mock(return_value={"id": artifact_id, "sha256": sha, "size_bytes": 40})),
    ]
    body = ComposeRequest(draft_version=0, plates={item.id: ["cache-key"]})
    if fault:
        with pytest.raises(JobConflict):
            build_composition(conn, UUID(project.project_id), project, body)
    else:
        result, sources = build_composition(conn, UUID(project.project_id), project, body)
        assert result.clips[0].frames == ["plate-0-0.png", "plate-0-1.png"]
        assert sources[0]["artifact_id"] == sources[1]["artifact_id"]


def test_recording_transcript_cannot_be_replaced_to_hide_a_wording_edit() -> None:
    from unittest.mock import Mock

    from menumotion_api.compose import build_composition

    project_id, audio_id = uuid4(), uuid4()
    project = checked_document(fixture_document(project_id))
    baseline = Segment(start=0, end=10, text="Original recording words")
    conn = Mock()
    conn.execute.side_effect = [
        Mock(
            fetchone=Mock(
                return_value={
                    "id": audio_id,
                    "sha256": "sha256:" + "a" * 64,
                    "size_bytes": 100,
                    "tool_versions": {},
                }
            )
        ),
        Mock(
            fetchone=Mock(
                return_value={
                    "segments": [baseline.model_dump()],
                    "transcript_status": "owner_supplied",
                }
            )
        ),
    ]
    body = ComposeRequest(
        draft_version=0,
        plates={},
        voiceover_artifact_id=audio_id,
        segments=[Segment(start=0, end=10, text="Edited claim that was never recorded")],
    )
    with pytest.raises(JobConflict, match="immutable"):
        build_composition(conn, project_id, project, body)
    assert conn.execute.call_count == 2


def test_final_render_has_no_burned_in_badges(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owner decision 2026-11-15: evidence strip and AI voice tag only on review renders."""
    from menumotion_agent import compose_sandbox

    inputs, output = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    plate = badge("illustration")
    (inputs / "plate-0-0.png").write_bytes(plate)
    value = Composition(
        clips=[Clip(scene=scene("silent"), frames=["plate-0-0.png"], fps=15, duration=2)],
        inputs=[Input(name="plate-0-0.png", sha256=digest(plate), size_bytes=len(plate))],
        recording_provenance="AI voice (Kokoro text-to-speech)",
        badges=False,
    )
    assert value.picture_height == value.height
    assert compose_sandbox.verify_video(tmp_path / "unused.mp4", value) == []
    commands = []

    def fake_run(args: list[str], **kwargs: object) -> bytes:
        commands.append(args)
        if "-version" in args:
            return b"fixture tool version\n"
        Path(args[-1]).write_bytes(b"fixture mp4")
        return b""

    monkeypatch.setattr(compose_sandbox, "run", fake_run)
    report = compose(inputs, output, value)
    clip_command = commands[0]
    filters = clip_command[clip_command.index("-filter_complex") + 1]
    assert "overlay=0:" not in filters and "AI voice" not in filters
    assert "-loop" not in clip_command
    assert report["badge_samples"] == []
    # Review renders keep both.
    review = value.model_copy(update={"badges": True})
    assert review.picture_height == review.height - 34


def test_completion_expects_no_badge_samples_for_final_render() -> None:
    value = request().model_copy(update={"badges": False})
    good = envelope(value)
    report = json.loads(base64.b64decode(good["composition.json"]))
    with pytest.raises(JobConflict):
        validate_outputs(json.dumps(good).encode(), value)
    report["badge_samples"] = []
    good["composition.json"] = base64.b64encode(json.dumps(report).encode()).decode()
    assert validate_outputs(json.dumps(good).encode(), value)[1]["badge_samples"] == []


def three_clips(seconds: float) -> Composition:
    item = scene("silent")
    names = [f"plate-{i}-0.png" for i in range(3)]
    return Composition(
        clips=[Clip(scene=item, frames=[name], fps=15, duration=seconds) for name in names],
        inputs=[Input(name=name, sha256="sha256:" + "a" * 64, size_bytes=1) for name in names],
    )


def test_composition_length_cap_is_480_seconds() -> None:
    assert sum(clip.duration for clip in three_clips(160).clips) == 480
    with pytest.raises(ValidationError, match="480"):
        three_clips(170)


def test_a_full_480_second_video_at_30_fps_fits_the_input_cap() -> None:
    # 2026-11-21: a 232 s storyboard (6,948 plates) hit the old 180 s cap of 5,401 inputs.
    item = scene()
    clips, inputs = [], [Input(name="voiceover.wav", sha256="sha256:" + "b" * 64, size_bytes=1)]
    for index in range(3):
        names = [f"plate-{index}-{frame}.png" for frame in range(160 * 30)]
        clips.append(Clip(scene=item, frames=names, fps=30, duration=160, audio_start=index * 160))
        inputs += [Input(name=name, sha256="sha256:" + "a" * 64, size_bytes=1) for name in names]
    assert len(Composition(clips=clips, inputs=inputs).inputs) == 480 * 30 + 1


def test_whole_frames_ignores_float_noise_on_the_voice_grid() -> None:
    from menumotion_agent.composition import whole_frames

    assert whole_frames(43 / 3 - 0.0) == 215 / 15
    assert whole_frames(28.666666666666668 - 14.333333333333334) == 215 / 15
    assert whole_frames(14.34) == 216 / 15
