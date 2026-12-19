"""Figure camera motion (rich video plan C): pure geometry and timing, no Manim."""

import pytest
from menumotion_agent.adapters import figure_motion as fm


def profile(size: int, inked: list[tuple[float, float]]) -> list[float]:
    return [0.2 if any(a * size <= i < b * size for a, b in inked) else 0.0 for i in range(size)]


def test_panels_split_at_blank_gutters_in_reading_order() -> None:
    rows = profile(400, [(0.0, 0.48), (0.52, 1.0)])
    columns = profile(600, [(0.0, 0.3), (0.35, 0.65), (0.7, 1.0)])
    panels = fm.detect_panels(rows, columns)
    assert len(panels) == 6
    assert panels[0][:2] == (0.0, 0.0) and panels[1][0] == pytest.approx(0.35)
    assert panels[3][1] == pytest.approx(0.52)  # second row starts after the gutter


def test_no_gutter_or_tiny_islands_mean_one_panel() -> None:
    assert fm.detect_panels(profile(300, [(0, 1)]), profile(300, [(0, 1)])) == [fm.FULL]
    # A 5% sliver (a label) is not a panel.
    columns = profile(300, [(0.0, 0.05), (0.1, 1.0)])
    assert fm.detect_panels(profile(300, [(0, 1)]), columns) == [fm.FULL]


def test_targets_follow_region_then_panels_then_a_drift() -> None:
    panels = [(0.0, 0.0, 0.5, 1.0), (0.5, 0.0, 0.5, 1.0)]
    region = (0.1, 0.1, 0.2, 0.2)
    assert fm.focus_targets(panels, 3, region) == [region] * 3
    assert fm.focus_targets(panels, 3, None) == [panels[0], panels[1], panels[0]]
    drift = fm.focus_targets([fm.FULL], 3, None)
    assert [box[0] for box in drift] == pytest.approx([0.0, 0.19, 0.38])
    assert all(box[2] == fm.DRIFT_SIDE for box in drift)
    assert fm.focus_targets(panels, 0, None) == []


@pytest.mark.parametrize(
    "target", [(0.0, 0.0, 0.1, 0.1), (0.8, 0.7, 0.2, 0.3), (0.2, 0.2, 0.9, 0.9), fm.FULL]
)
def test_crop_box_is_square_in_figure_units_clamped_and_zoom_limited(
    target: fm.Box,
) -> None:
    left, top, width, height = fm.frame_box(target)
    assert width == height  # keeps the figure's aspect: no distortion
    assert 1 / fm.MAX_ZOOM <= width <= 1.0
    assert 0.0 <= left <= 1.0 - width and 0.0 <= top <= 1.0 - height


def test_camera_wipes_visits_each_target_then_pulls_back() -> None:
    targets = [fm.frame_box(b) for b in ((0, 0, 0.4, 0.4), (0.6, 0.6, 0.4, 0.4))]
    duration = 15.0
    wipe, back, starts = fm.schedule(duration, 2)
    assert 0 < wipe < starts[0] < starts[1] < back < duration
    assert fm.camera(0.0, duration, targets) == (fm.FULL, None)
    settled = starts[0] + fm.MOVE_S + 0.01
    assert fm.camera(settled, duration, targets) == (targets[0], 0)
    assert fm.camera(starts[1] + fm.MOVE_S + 0.01, duration, targets) == (targets[1], 1)
    assert fm.camera(duration, duration, targets) == (fm.FULL, None)
    assert fm.wipe_fraction(0.0, duration, False) == 0.0
    assert fm.wipe_fraction(wipe, duration, False) == 1.0


def test_callouts_appear_in_order_and_all_show_in_stills() -> None:
    duration, count = 15.0, 3
    _, back, starts = fm.schedule(duration, count)
    for index in range(count):
        assert fm.callout_alpha(index, starts[index] - 0.01, duration, count, False) == 0.0
        assert fm.callout_alpha(index, back, duration, count, False) == 1.0
        assert fm.callout_alpha(index, 0.0, duration, count, True) == 1.0
