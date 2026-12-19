from collections.abc import Callable
from typing import Any

import pytest
from menumotion_api.planner.source_checks import MAX_ROWS, source_issues

from menumotion_specs.models import (
    AdapterName,
    ArtifactRef,
    DatasetAnchor,
    DatasetEvidence,
    EvidencePack,
    FigureEvidence,
    Narration,
    PageAnchor,
    RowFilter,
    SceneSpec,
    SourceRef,
    Visual,
)

HASH = "sha256:" + "0" * 64


def make_dataset(
    dataset_id: str = "d1",
    columns: tuple[str, ...] = ("x", "y"),
    units: dict[str, str] | None = None,
    row_filter: RowFilter | None = None,
) -> DatasetEvidence:
    return DatasetEvidence(
        id=dataset_id,
        description="Test dataset",
        evidence_label="recorded_data",
        source=DatasetAnchor(dataset_hash=HASH, columns=list(columns), row_filter=row_filter),
        units=units if units is not None else {column: "1" for column in columns},
    )


def make_figure(figure_id: str = "f1") -> FigureEvidence:
    return FigureEvidence(
        id=figure_id,
        caption="Test figure",
        evidence_label="recorded_data",
        source=PageAnchor(artifact_hash=HASH, page=1, quote="caption"),
        artifact=ArtifactRef(name="figure", sha256=HASH),
    )


def make_source(evidence_id: str = "f1") -> SourceRef:
    return SourceRef(
        evidence_id=evidence_id,
        anchor=PageAnchor(artifact_hash=HASH, page=1, quote="caption"),
    )


def make_scene(
    scene_id: str = "s1",
    params: dict[str, Any] | None = None,
    adapter: AdapterName = "matplotlib",
    sources: list[SourceRef] | None = None,
    title: str = "Chart",
) -> SceneSpec:
    return SceneSpec(
        id=scene_id,
        title=title,
        evidence_label="recorded_data",
        narration=Narration(source="voiceover", start=0, end=1, text="narration"),
        sources=sources or [],
        visual=Visual(adapter=adapter, template="line_chart@1", params=params or {}),
    )


def fixed_rows(rows: list[dict[str, str]]) -> Callable[[str], list[dict[str, str]]]:
    return lambda _: rows


def base_params(**extra: object) -> dict[str, object]:
    return {"dataset_id": "d1", "x": "x", "y": "y", **extra}


def test_unit_mismatch_fires_and_matching_units_do_not() -> None:
    pack = EvidencePack(
        items=[
            make_dataset(
                columns=("x", "y", "lo", "hi"),
                units={"x": "1", "y": "mg/L", "lo": "mg", "hi": "mg/L"},
            )
        ]
    )
    rows = [{"x": "1", "y": "2", "lo": "1", "hi": "3"}]
    scene = make_scene(params=base_params(band=["lo", "hi"]))

    issues = source_issues([scene], pack, lambda _: rows)

    mismatches = [issue for issue in issues if issue.code == "source_unit_mismatch"]
    assert len(mismatches) == 1
    assert mismatches[0].severity == "error"
    assert "Chart" in mismatches[0].message
    assert "lo" in mismatches[0].message and "y" in mismatches[0].message
    assert mismatches[0].field_path == "scenes/s1/visual/params/band"
    assert mismatches[0].evidence_ids == ["d1"]

    matching = make_dataset(
        columns=("x", "y", "lo", "hi"),
        units={"x": "1", "y": "mg/L", "lo": "mg/L", "hi": "mg/L"},
    )
    assert not any(
        issue.code == "source_unit_mismatch"
        for issue in source_issues([scene], EvidencePack(items=[matching]), lambda _: rows)
    )


@pytest.mark.parametrize("column", ["y_sd", "y sd", "sd_y", "sd(y)", "Y_SD"])
def test_uncertainty_omitted_for_known_patterns(column: str) -> None:
    pack = EvidencePack(
        items=[make_dataset(columns=("x", "y", column), units={"x": "1", "y": "m", column: "m"})]
    )
    rows = [{"x": "1", "y": "2", column: "0.1"}]

    issues = source_issues([make_scene(params=base_params())], pack, lambda _: rows)

    omitted = [issue for issue in issues if issue.code == "source_uncertainty_omitted"]
    assert len(omitted) == 1
    assert omitted[0].severity == "warning"
    assert column in omitted[0].message and "Chart" in omitted[0].message

    banded = source_issues(
        [make_scene(params=base_params(band=[column, column]))], pack, lambda _: rows
    )
    assert not any(issue.code == "source_uncertainty_omitted" for issue in banded)


def test_band_naming_absent_columns_is_ignored() -> None:
    pack = EvidencePack(
        items=[make_dataset(columns=("x", "y", "y_sd"), units={"x": "1", "y": "m", "y_sd": "m"})]
    )
    rows = [{"x": "1", "y": "2", "y_sd": "0.1"}]
    scene = make_scene(params=base_params(band=["missing", "also_missing"]))

    issues = source_issues([scene], pack, lambda _: rows)

    assert [issue.code for issue in issues] == ["source_uncertainty_omitted"]


def test_uncertainty_omitted_requires_matching_unit() -> None:
    pack = EvidencePack(
        items=[make_dataset(columns=("x", "y", "y_sd"), units={"x": "1", "y": "m", "y_sd": "s"})]
    )
    rows = [{"x": "1", "y": "2", "y_sd": "0.1"}]

    issues = source_issues([make_scene(params=base_params())], pack, lambda _: rows)

    assert not any(issue.code == "source_uncertainty_omitted" for issue in issues)


def test_missing_values_count_and_clean_rows() -> None:
    pack = EvidencePack(items=[make_dataset()])
    rows = [
        {"x": "1", "y": "2"},
        {"x": "", "y": "3"},
        {"x": "4", "y": "nan"},
        {"x": "bad", "y": "5"},
    ]

    issues = source_issues([make_scene(params=base_params())], pack, lambda _: rows)

    missing = [issue for issue in issues if issue.code == "source_missing_values"]
    assert len(missing) == 1
    assert missing[0].severity == "warning"
    assert "3 of 4" in missing[0].message
    assert "x" in missing[0].message and "y" in missing[0].message
    assert "Chart" in missing[0].message
    assert missing[0].evidence_ids == ["d1"]

    clean = [{"x": "1", "y": "2"}, {"x": "3", "y": "4"}]
    assert not any(
        issue.code == "source_missing_values"
        for issue in source_issues([make_scene(params=base_params())], pack, lambda _: clean)
    )


def test_rows_are_capped_at_max_rows() -> None:
    pack = EvidencePack(items=[make_dataset()])
    rows = [{"x": "1", "y": "2"}] * MAX_ROWS + [{"x": "", "y": "3"}]
    rows[10] = {"x": "", "y": "3"}

    issues = source_issues([make_scene(params=base_params())], pack, lambda _: rows)

    missing = next(issue for issue in issues if issue.code == "source_missing_values")
    assert f"1 of {MAX_ROWS} rows" in missing.message


def test_scale_wide_fires_only_for_all_positive_values() -> None:
    pack = EvidencePack(items=[make_dataset()])
    scene = make_scene(params=base_params())

    wide = source_issues([scene], pack, lambda _: [{"x": "1", "y": "1"}, {"x": "2", "y": "5000"}])
    info = [issue for issue in wide if issue.code == "source_scale_wide"]
    assert len(info) == 1
    assert info[0].severity == "info"
    assert "y" in info[0].message and "Chart" in info[0].message
    assert (
        "values span more than three orders of magnitude; a linear axis may hide "
        "small values" in info[0].message
    )
    assert info[0].field_path == "scenes/s1/visual/params/y"

    assert not any(
        issue.code == "source_scale_wide"
        for issue in source_issues(
            [scene], pack, lambda _: [{"x": "1", "y": "1"}, {"x": "2", "y": "500"}]
        )
    )
    assert not any(
        issue.code == "source_scale_wide"
        for issue in source_issues(
            [scene], pack, lambda _: [{"x": "1", "y": "-1"}, {"x": "2", "y": "5000"}]
        )
    )


def test_fit_domain_fires_only_for_saturating_fit_with_negative_x() -> None:
    pack = EvidencePack(items=[make_dataset()])
    rows = [{"x": "-1", "y": "1"}, {"x": "2", "y": "2"}]

    issues = source_issues([make_scene(params=base_params(fit="saturating"))], pack, lambda _: rows)
    fit = [issue for issue in issues if issue.code == "source_fit_domain"]
    assert len(fit) == 1
    assert fit[0].severity == "warning"
    assert "x" in fit[0].message and "Chart" in fit[0].message
    assert fit[0].field_path == "scenes/s1/visual/params/fit"

    for params in (base_params(), base_params(fit="linear")):
        assert not any(
            issue.code == "source_fit_domain"
            for issue in source_issues([make_scene(params=params)], pack, lambda _: rows)
        )
    assert not any(
        issue.code == "source_fit_domain"
        for issue in source_issues(
            [make_scene(params=base_params(fit="saturating"))],
            pack,
            lambda _: [{"x": "1", "y": "1"}],
        )
    )


def test_mixed_conditions_and_exemptions() -> None:
    pack = EvidencePack(items=[make_dataset(columns=("x", "y", "condition"))])
    rows = [
        {"x": "1", "y": "2", "condition": "b"},
        {"x": "2", "y": "3", "condition": "a"},
        {"x": "3", "y": "4", "condition": "c"},
    ]

    issues = source_issues([make_scene(params=base_params())], pack, lambda _: rows)
    mixed = [issue for issue in issues if issue.code == "source_conditions_mixed"]
    assert len(mixed) == 1
    assert mixed[0].severity == "warning"
    assert "condition" in mixed[0].message
    assert "(a, b, c)" in mixed[0].message
    assert "Chart" in mixed[0].message
    assert mixed[0].evidence_ids == ["d1"]

    for params in (
        base_params(group_by="condition"),
        base_params(filter={"column": "condition", "values": ["a"]}),
    ):
        assert not any(
            issue.code == "source_conditions_mixed"
            for issue in source_issues([make_scene(params=params)], pack, lambda _: rows)
        )

    filtered_pack = EvidencePack(
        items=[
            make_dataset(
                columns=("x", "y", "condition"),
                row_filter=RowFilter(column="condition", values=["a", "b"]),
            )
        ]
    )
    assert not any(
        issue.code == "source_conditions_mixed"
        for issue in source_issues(
            [make_scene(params=base_params())], filtered_pack, lambda _: rows
        )
    )


def test_mixed_conditions_ignores_numeric_and_large_sets() -> None:
    numeric_rows = [
        {"x": "1", "y": "2", "condition": "1"},
        {"x": "2", "y": "3", "condition": "2"},
        {"x": "3", "y": "4", "condition": "3"},
    ]
    many_rows = [{"x": str(i), "y": str(i), "condition": f"group_{i}"} for i in range(21)]
    pack = EvidencePack(items=[make_dataset(columns=("x", "y", "condition"))])

    for current in (numeric_rows, many_rows):
        assert not any(
            issue.code == "source_conditions_mixed"
            for issue in source_issues(
                [make_scene(params=base_params())], pack, fixed_rows(current)
            )
        )


def test_mixed_conditions_lists_at_most_five_sorted_values() -> None:
    pack = EvidencePack(items=[make_dataset(columns=("x", "y", "condition"))])
    rows = [{"x": str(i), "y": str(i), "condition": letter} for i, letter in enumerate("fedcba")]

    issues = source_issues([make_scene(params=base_params())], pack, lambda _: rows)

    mixed = next(issue for issue in issues if issue.code == "source_conditions_mixed")
    assert "(a, b, c, d, e, …)" in mixed.message
    assert "f," not in mixed.message


def test_conflict_figure_dataset_fires_and_does_not() -> None:
    pack = EvidencePack(items=[make_dataset(), make_figure()])
    scene = make_scene(params=base_params(), sources=[make_source()])
    rows = [{"x": "1", "y": "2"}]

    issues = source_issues([scene], pack, lambda _: rows, {"f1": "d0"})

    conflicts = [issue for issue in issues if issue.code == "source_conflict_figure_dataset"]
    assert len(conflicts) == 1
    assert conflicts[0].severity == "warning"
    assert "f1" in conflicts[0].message
    assert "d1" in conflicts[0].message and "d0" in conflicts[0].message
    assert "Chart" in conflicts[0].message
    assert conflicts[0].evidence_ids == ["f1", "d1", "d0"]
    assert conflicts[0].field_path == "scenes/s1/visual/params/dataset_id"

    for links, sources in (({"f1": "d1"}, [make_source()]), ({}, [make_source()]), ({}, [])):
        assert not any(
            issue.code == "source_conflict_figure_dataset"
            for issue in source_issues(
                [make_scene(params=base_params(), sources=sources)],
                pack,
                lambda _: rows,
                links,
            )
        )


def test_rows_are_cached_and_other_scenes_are_skipped() -> None:
    pack = EvidencePack(items=[make_dataset()])
    rows = [{"x": "1", "y": "2"}, {"x": "", "y": "3"}]
    calls: list[str] = []

    def rows_for(dataset_id: str) -> list[dict[str, str]]:
        calls.append(dataset_id)
        return rows

    scenes = [
        make_scene(scene_id="s1", params=base_params()),
        make_scene(scene_id="s2", params=base_params()),
        make_scene(scene_id="s3", params=base_params(), adapter="manim"),
        make_scene(scene_id="s4", params={"x": "x", "y": "y"}),
        make_scene(scene_id="s5", params={**base_params(), "dataset_id": "missing"}),
    ]

    issues = source_issues(scenes, pack, rows_for)

    assert calls == ["d1"]
    assert [issue.field_path for issue in issues] == [
        "scenes/s1/visual/params/dataset_id",
        "scenes/s2/visual/params/dataset_id",
    ]
    assert all(issue.code == "source_missing_values" for issue in issues)


def test_issues_follow_scene_then_check_order() -> None:
    pack = EvidencePack(
        items=[
            make_dataset(
                columns=("x", "y", "y_sd", "condition"),
                units={"x": "1", "y": "m", "y_sd": "m", "condition": "1"},
            ),
            make_figure(),
        ]
    )
    rows = [
        {"x": "-1", "y": "1", "y_sd": "0.1", "condition": "b"},
        {"x": "2", "y": "10000", "y_sd": "0.2", "condition": "a"},
        {"x": "bad", "y": "", "y_sd": "0.3", "condition": "c"},
    ]
    scene = make_scene(params=base_params(fit="saturating"), sources=[make_source()])

    issues = source_issues([scene], pack, lambda _: rows, {"f1": "d0"})

    assert [issue.code for issue in issues] == [
        "source_uncertainty_omitted",
        "source_missing_values",
        "source_scale_wide",
        "source_fit_domain",
        "source_conditions_mixed",
        "source_conflict_figure_dataset",
    ]


def test_only_rows_the_chart_draws_are_checked() -> None:
    dataset = make_dataset(
        columns=("x", "y", "kind", "site"),
        row_filter=RowFilter(column="kind", values=["measured"]),
    )
    rows = [
        {"x": "1", "y": "2", "kind": "measured", "site": "A"},
        {"x": "2", "y": "", "kind": "interpolated", "site": "B"},
        {"x": "3", "y": "4", "kind": "measured", "site": "A"},
        {"x": "4", "y": "5", "kind": "measured", "site": "B"},
    ]
    scene = make_scene(params=base_params(filter={"column": "site", "values": ["A"]}))
    issues = source_issues([scene], EvidencePack(items=[dataset]), lambda _: rows)
    # The interpolated row (missing y) and site B are outside the drawn rows.
    assert issues == []


def test_short_csv_rows_with_none_cells_do_not_crash() -> None:
    dataset = make_dataset(columns=("x", "y", "group"))
    rows: list[dict[str, str]] = [
        {"x": "1", "y": "2", "group": "a"},
        {"x": "2", "y": None, "group": None},  # type: ignore[dict-item]
    ]
    issues = source_issues(
        [make_scene(params=base_params())], EvidencePack(items=[dataset]), lambda _: rows
    )
    assert [issue.code for issue in issues] == ["source_missing_values"]


def test_rows_already_filtered_by_frozen_rows_are_still_checked() -> None:
    # frozen_rows applies the anchor's row filter and drops the filter column.
    dataset = make_dataset(
        columns=("x", "y"), row_filter=RowFilter(column="kind", values=["measured"])
    )
    rows = [{"x": "1", "y": "2"}, {"x": "2", "y": ""}]
    issues = source_issues(
        [make_scene(params=base_params())], EvidencePack(items=[dataset]), fixed_rows(rows)
    )
    assert [issue.code for issue in issues] == ["source_missing_values"]
