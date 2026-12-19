"""Workflow regressions: palettes, renderer mix, status tags,
outage backoff, host render mode, Preferences extras, approval and automatic voice.
Fake providers only; no model calls."""

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from menumotion_agent import host_runner
from menumotion_api.intake import preference_corrections
from menumotion_api.intake_rules import preference_extras
from menumotion_api.planner import generated_video
from menumotion_api.planner.contracts import ProposedScene
from menumotion_api.planner.generated_video import (
    ProviderOutage,
    run_with_backoff,
    status_tag_errors,
)
from menumotion_api.planner.palettes import (
    BY_ID,
    PALETTES,
    contrast,
    paper_field,
    pick_palette,
    recent_palette_ids,
    separation,
)
from menumotion_api.planner.renderers import generation_for, renderer_mix, requested_renderer
from menumotion_api.production import approval_warnings

# --- Palettes (Step 3, items 6-8) ---------------------------------------------------


@pytest.mark.parametrize("palette", PALETTES, ids=lambda p: p.id)
def test_every_palette_is_readable_and_colour_blind_safe(palette: Any) -> None:
    assert contrast(palette.foreground, palette.background) >= 7
    assert all(contrast(accent, palette.background) >= 3 for accent in palette.accents)
    assert 2 <= len(palette.accents) <= 6
    # Accents stay apart under normal vision and simulated colour-vision deficiency.
    assert separation(palette.accents) >= 8


def test_library_ids_and_backgrounds_are_unique() -> None:
    assert len(BY_ID) == len(PALETTES) >= 20
    assert len({p.background.upper() for p in PALETTES}) == len(PALETTES)


def test_pick_is_deterministic_and_follows_the_look() -> None:
    assert pick_palette("project-1") == pick_palette("project-1")
    assert pick_palette("project-1", look="light").tone == "light"
    assert pick_palette("project-1", look="dark").tone == "dark"
    assert pick_palette("project-1", look="paper").tone == "light"
    assert "warm" in pick_palette("project-1", mood="warm").moods


def test_pick_skips_recent_palettes_when_others_remain() -> None:
    first = pick_palette("seed", look="dark")
    second = pick_palette("seed", look="dark", recent=[first.id])
    assert second.id != first.id
    every_dark = [p.id for p in PALETTES if p.tone == "dark"]
    # Only the last five count; with everything recent the pick still succeeds.
    assert pick_palette("seed", look="dark", recent=every_dark).tone == "dark"


def test_recent_palettes_are_recognised_by_background() -> None:
    assert recent_palette_ids(["#0b1220", "#123456"]) == ["midnight-okabe"]


def test_paper_field_reads_the_brief() -> None:
    assert paper_field("DNA origami walker and kinesin motor protein") == "biology"
    assert paper_field("nothing relevant") is None


# --- Renderer choice (Step 3, R1/R3) -------------------------------------------------


def scene(index: int, renderer: str | None = None, fit: int = 0) -> ProposedScene:
    return ProposedScene.model_validate(
        {
            "id": f"s{index}",
            "title": f"Scene {index}",
            "evidence_label": "illustration",
            "narration": "Narration.",
            "duration_s": 10,
            "evidence_ids": [],
            "template": "stage_sequence@1",
            "renderer": renderer,
            "three_d_fit": fit,
        }
    )


def test_missing_renderers_default_to_manim_without_promotion_for_short_storyboards() -> None:
    mixed = renderer_mix([scene(1, fit=3), scene(2, fit=3)])
    assert [s.renderer for s in mixed] == ["manim", "manim"]


def test_minimum_variety_promotes_the_most_spatial_scenes() -> None:
    mixed = renderer_mix([scene(1, fit=1), scene(2, fit=3), scene(3, fit=2), scene(4, fit=0)])
    renderers = {s.id: s.renderer for s in mixed}
    assert renderers == {
        "s1": "manim",
        "s2": "blender_cycles",
        "s3": "blender_workbench",
        "s4": "manim",
    }
    assert "Promoted for renderer variety" in (mixed[1].renderer_reason or "")


def test_flat_scenes_and_charts_are_never_promoted() -> None:
    flat = renderer_mix([scene(i, fit=0) for i in range(5)])
    assert {s.renderer for s in flat} == {"manim"}
    charts = renderer_mix([scene(i, fit=3) for i in range(5)], is_chart=lambda _: True)
    assert {s.renderer for s in charts} == {"manim"}


def test_existing_choices_are_kept() -> None:
    chosen = [
        scene(1, "blender_cycles", 3),
        scene(2, "blender_workbench", 2),
        scene(3, "manim", 3),
        scene(4, "manim", 3),
    ]
    assert [s.renderer for s in renderer_mix(chosen)] == [s.renderer for s in chosen]


def test_generation_record_follows_the_renderer() -> None:
    cycles = generation_for(scene(1, "blender_cycles"))
    assert cycles is not None
    assert (cycles.adapter, cycles.render_style) == ("blender_code", "realistic")
    workbench = generation_for(scene(1, "blender_workbench"))
    assert workbench is not None and workbench.render_style == "shaded"
    manim = generation_for(scene(1, "manim"))
    assert manim is not None and manim.adapter == "manim_code"
    assert generation_for(scene(1)) is None


def test_author_treatment_preserves_data_and_original_figure_routes() -> None:
    chosen = renderer_mix(
        [scene(1, fit=0), scene(2), scene(3)],
        is_chart=lambda name: name == "chart@1",
        is_source_image=lambda s: s.id == "s3",
        requested="blender_cycles",
    )
    assert [s.renderer for s in chosen] == ["blender_cycles", "blender_cycles", "manim"]
    chart = scene(4).model_copy(update={"template": "chart@1"})
    assert renderer_mix([chart], is_chart=lambda _: True, requested="blender_cycles")[
        0
    ] == chart.model_copy(update={"renderer": "manim"})


def test_scoped_cinematic_request_uses_cycles() -> None:
    assert requested_renderer("Make this a cinematic 3D scene.", "manim") == "blender_cycles"


# --- Status tags (Step 5.5b) ---------------------------------------------------------


def test_status_tag_text_is_rejected_but_content_is_not() -> None:
    code = (
        'a = Text("Schematic")\nb = Text("AI voice", font_size=18)\n'
        'c = Text("A schematic of the walker")\nobj.body = "Illustration"\n'
    )
    errors = status_tag_errors(code)
    assert len(errors) == 3
    assert not status_tag_errors('Text("Walking on the track")')


# --- Provider outages (Step 2.1) ------------------------------------------------------


def test_outage_backs_off_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(generated_video, "OUTAGE_BACKOFF_SECONDS", (0, 0))
    replies = iter(
        [{"status": "failed", "error_code": "unavailable"}, {"status": "succeeded", "id": "1"}]
    )
    heartbeat = MagicMock()
    assert run_with_backoff(lambda: next(replies), heartbeat)["status"] == "succeeded"


def test_lasting_outage_stops_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(generated_video, "OUTAGE_BACKOFF_SECONDS", (0, 0))
    calls: list[int] = []

    def down() -> dict[str, Any]:
        calls.append(1)
        return {"status": "failed", "error_code": "deadline"}

    with pytest.raises(ProviderOutage):
        run_with_backoff(down, MagicMock())
    assert len(calls) == 3


def test_other_failures_are_returned_without_retry() -> None:
    calls: list[int] = []

    def invalid() -> dict[str, Any]:
        calls.append(1)
        return {"status": "failed", "error_code": "invalid_output"}

    assert run_with_backoff(invalid, MagicMock())["error_code"] == "invalid_output"
    assert len(calls) == 1


# --- Host render mode (Step 6) --------------------------------------------------------


def test_render_mode_defaults_to_sandbox_and_refuses_host_outside_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MENUMOTION_RENDER_MODE", raising=False)
    assert host_runner.render_mode() == "sandbox"
    monkeypatch.setenv("MENUMOTION_RENDER_MODE", "host")
    monkeypatch.setenv("MENUMOTION_ENVIRONMENT", "local")
    assert host_runner.render_mode() == "host"
    assert host_runner.uses_host("menumotion-manim:local")
    assert not host_runner.uses_host("menumotion-ingest:local")
    monkeypatch.setenv("MENUMOTION_ENVIRONMENT", "production")
    with pytest.raises(host_runner.HostModeRefused):
        host_runner.render_mode()
    monkeypatch.setenv("MENUMOTION_RENDER_MODE", "nonsense")
    with pytest.raises(host_runner.HostModeRefused):
        host_runner.render_mode()


def test_run_render_keeps_the_sandbox_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MENUMOTION_RENDER_MODE", raising=False)
    sandbox = MagicMock(return_value={"status": "accepted"})
    monkeypatch.setattr("menumotion_agent.ingest_runner.run_ingest", sandbox)
    host = MagicMock()
    monkeypatch.setattr(host_runner, "run_host", host)
    stop = threading.Event()
    host_runner.run_render(
        Path("in"), Path("out"), MagicMock(), stop, image="menumotion-manim:local"
    )
    assert sandbox.called and not host.called


def test_host_runner_uses_the_sandbox_protocol_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MENUMOTION_RENDER_MODE", "host")
    monkeypatch.setenv("MENUMOTION_ENVIRONMENT", "local")
    inputs, output = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    (inputs / "request.json").write_text("{}")  # rejected without rendering anything
    report = host_runner.run_host(
        inputs, output, MagicMock(), threading.Event(), timeout_seconds=60
    )
    assert report["status"] == "rejected"
    assert (output / "isolation.json").read_text() == '{"render_mode": "host"}'


def test_output_size_limits_parse() -> None:
    assert host_runner._size_limit("16m") == 16 * 1024**2
    with pytest.raises(ValueError):
        host_runner._size_limit("lots")


# --- Preferences (Step 1) -------------------------------------------------------------


def preferences(**video: Any) -> dict[str, Any]:
    return {
        "duration_seconds": 300,
        "include_lab": False,
        "include_video": True,
        "include_page": True,
        "research_video": {
            "narration": "ai",
            "voice": "bf_emma",
            "sections": ["Introduction", "Methodology", "Results"],
            "look": "dark",
            "colour_mood": "cool",
            **video,
        },
    }


def test_preferences_own_length_outputs_and_narration() -> None:
    assert preference_corrections(preferences()) == {
        "duration_s": 300,
        "narration": {"mode": "ai", "voice": "bf_emma"},
        "outputs": {"video": True, "lab": False, "page": True},
    }


def test_unticked_sections_become_left_out_topics_and_look_is_frozen() -> None:
    extras = preference_extras(preferences())
    assert "limitations" in extras["omitted_elements"]
    assert "results" not in extras["omitted_elements"]
    assert extras["look"] == {"look": "dark", "colour_mood": "cool"}
    assert preference_extras({"duration_seconds": 120}) == {}


# --- Approval (Step 5.6) --------------------------------------------------------------


def test_not_generated_scenes_block_approval_by_name() -> None:
    document = {
        "storyboard": {
            "scenes": [
                {
                    "id": "s1",
                    "unresolved": [
                        {"code": "scene_not_generated", "severity": "error", "message": "x"}
                    ],
                }
            ]
        }
    }
    warnings = approval_warnings(
        SimpleNamespace(is_fixture=True, status="storyboard_review"),
        {"stale": False, "document": document},
        {"project_issues": []},
    )
    assert "Generate these scenes first (not generated yet): s1" in warnings


# --- Automatic AI voice (Step 1.4) ------------------------------------------------------


def voice_document(text: str, end: float = 5) -> dict[str, Any]:
    return {
        "storyboard": {
            "scenes": [{"id": "s1", "narration": {"text": text, "start": 0, "end": end}}]
        }
    }


@pytest.fixture
def voice(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    import menumotion_api.ai_voice as ai_voice

    enqueue = MagicMock()
    monkeypatch.setattr(ai_voice, "enqueue_voice", enqueue)
    monkeypatch.setattr(ai_voice, "Queue", MagicMock())
    monkeypatch.setattr(
        "menumotion_api.production_narration.frozen_narration",
        lambda conn, pid: {
            "document": {"report": {"narration": {"mode": "ai", "voice": "am_adam"}}}
        },
    )
    monkeypatch.setattr(
        "menumotion_api.config.Settings.from_env",
        classmethod(lambda cls: SimpleNamespace(database_url="postgresql://unused")),
    )
    return enqueue


def conn(status: str = "storyboard_review") -> MagicMock:
    fake = MagicMock()
    fake.execute.return_value.fetchone.return_value = {"status": status}
    return fake


def test_narration_edits_remake_the_ai_voice(voice: MagicMock) -> None:
    from menumotion_api.ai_voice import auto_voice

    auto_voice(conn(), MagicMock(), 3, voice_document("Old words."), voice_document("New words."))
    assert voice.called
    assert voice.call_args.args[5] == "am_adam"
    assert voice.call_args.kwargs == {"natural": True}


def test_timing_only_edits_and_other_states_leave_the_voice(voice: MagicMock) -> None:
    from menumotion_api.ai_voice import auto_voice

    auto_voice(conn(), MagicMock(), 3, voice_document("Same."), voice_document("Same.", end=9))
    auto_voice(conn("final_review"), MagicMock(), 3, voice_document("A."), voice_document("B."))
    assert not voice.called
