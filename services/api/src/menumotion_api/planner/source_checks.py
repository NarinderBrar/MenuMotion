"""Deterministic checks of chart scenes against their cited dataset rows."""

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Literal

from menumotion_api.planner.numeric_check import normalize_unit
from menumotion_specs.models import DatasetEvidence, EvidencePack, Issue, SceneSpec

MAX_ROWS = 5000

UNCERTAINTY_SUFFIXES = (
    "sd",
    "std",
    "se",
    "sem",
    "err",
    "error",
    "ci",
    "ci_low",
    "ci_high",
    "lower",
    "upper",
    "uncertainty",
)

Severity = Literal["info", "warning", "error", "critical"]


def _issue(
    scene: SceneSpec,
    code: str,
    severity: Severity,
    message: str,
    key: str,
    evidence_ids: Sequence[str],
) -> Issue:
    return Issue(
        code=code,
        severity=severity,
        message=f'Scene "{scene.title}" {message}',
        field_path=f"scenes/{scene.id}/visual/params/{key}",
        evidence_ids=list(evidence_ids),
    )


def _number(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _band_columns(value: object) -> tuple[str, str] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    low, high = value
    if not isinstance(low, str) or not isinstance(high, str):
        return None
    return low, high


def _cell(row: Mapping[str, str | None], column: str) -> str:
    """CSV readers give None for cells missing from short rows."""
    return (row.get(column) or "").strip()


def _keep(rows: list[dict[str, str]], column: str | None, values: object) -> list[dict[str, str]]:
    if column is None or not isinstance(values, (list, tuple)):
        return rows
    if rows and column not in rows[0]:
        # frozen_rows already applied this filter and dropped the column.
        return rows
    wanted = {str(value) for value in values}
    return [row for row in rows if _cell(row, column) in wanted]


def _filter_column(value: object) -> str | None:
    if isinstance(value, dict):
        column = value.get("column")
        if isinstance(column, str):
            return column
    return None


def _uncertainty_column(columns: Sequence[str], units: Mapping[str, str], y: str) -> str | None:
    y_key = y.casefold()
    y_unit = normalize_unit(units[y])
    for column in columns:
        key = column.casefold()
        if not any(
            key == pattern
            for suffix in UNCERTAINTY_SUFFIXES
            for pattern in (
                f"{y_key}_{suffix}",
                f"{y_key} {suffix}",
                f"{suffix}_{y_key}",
                f"{suffix}({y_key})",
            )
        ):
            continue
        unit = units.get(column)
        if unit is not None and normalize_unit(unit) == y_unit:
            return column
    return None


def source_issues(
    scenes: Sequence[SceneSpec],
    pack: EvidencePack,
    rows_for: Callable[[str], list[dict[str, str]]],
    figure_links: Mapping[str, str] | None = None,
) -> list[Issue]:
    datasets = {item.id: item for item in pack.items if isinstance(item, DatasetEvidence)}
    row_cache: dict[str, list[dict[str, str]]] = {}
    issues: list[Issue] = []

    for scene in scenes:
        if scene.visual is None or scene.visual.adapter != "matplotlib":
            continue
        params = scene.visual.params
        dataset_id = params.get("dataset_id")
        if not isinstance(dataset_id, str) or dataset_id not in datasets:
            continue
        dataset = datasets[dataset_id]
        units = dataset.units
        columns = dataset.source.columns

        if dataset_id not in row_cache:
            row_cache[dataset_id] = rows_for(dataset_id)[:MAX_ROWS]
        # Only the rows the chart draws: the anchor's row filter, then the scene filter.
        rows = row_cache[dataset_id]
        if dataset.source.row_filter is not None:
            rows = _keep(rows, dataset.source.row_filter.column, dataset.source.row_filter.values)
        scene_filter_param = params.get("filter")
        if isinstance(scene_filter_param, dict):
            rows = _keep(rows, _filter_column(scene_filter_param), scene_filter_param.get("values"))

        def add(
            code: str,
            severity: Severity,
            message: str,
            key: str,
            evidence_ids: Sequence[str],
            current: SceneSpec = scene,
        ) -> None:
            issues.append(_issue(current, code, severity, message, key, evidence_ids))

        x = params.get("x")
        y = params.get("y")
        x_column = x if isinstance(x, str) and x in units else None
        y_column = y if isinstance(y, str) and y in units else None
        from menumotion_agent.adapters.priority_charts import TEMPLATES, column_roles, compile_grid

        priority = scene.visual.template in TEMPLATES
        categorical_roles: list[str] = []
        numeric_roles: list[str] = []
        if priority:
            try:
                from menumotion_api.results.build import build_result
                from menumotion_api.results.npz import read_result
                from menumotion_specs.models import RenderSpec, Timing

                categorical_roles, numeric_roles = column_roles(scene.visual.template, dict(params))
                y_column = numeric_roles[0] if numeric_roles[0] in units else None
                metadata, data = read_result(build_result(dataset, rows))
                spec = RenderSpec(
                    adapter="matplotlib",
                    adapter_version="source-review",
                    template=scene.visual.template,
                    params=params,
                    inputs=[],
                    timing=Timing(fps=30, frames=1),
                    quality="still",
                    resolution=[960, 540],
                    alpha=False,
                    seed=42,
                )
                compile_grid(data, spec, metadata)
            except (ValueError, KeyError) as error:
                add(
                    "chart_source_contract",
                    "error",
                    str(error).splitlines()[0],
                    "dataset_id",
                    [dataset_id],
                )

        uncertainty = params.get("uncertainty")
        band = (
            _band_columns([uncertainty.get("low"), uncertainty.get("high")])
            if priority and isinstance(uncertainty, dict)
            else _band_columns(params.get("band"))
        )
        band_columns = tuple(column for column in band if column in units) if band else ()
        if band_columns and y_column is not None:
            y_unit = normalize_unit(units[y_column])
            for column in band_columns:
                unit = units.get(column)
                if unit is not None and normalize_unit(unit) != y_unit:
                    add(
                        "source_unit_mismatch",
                        "error",
                        f'plots y column "{y_column}" in {units[y_column]} but band '
                        f'column "{column}" uses {unit}.',
                        "band",
                        [dataset_id],
                    )

        if not band_columns and y_column is not None:
            omitted = _uncertainty_column(columns, units, y_column)
            if omitted is not None:
                add(
                    "source_uncertainty_omitted",
                    "warning",
                    f'plots "{y_column}" without a band although dataset column '
                    f'"{omitted}" has the same unit and looks like uncertainty.',
                    "band",
                    [dataset_id],
                )

        checked_columns = (
            numeric_roles if priority else [c for c in (x_column, y_column) if c is not None]
        )
        if checked_columns:
            names = " and ".join(f'"{c}"' for c in checked_columns)
            missing = sum(
                1
                for row in rows
                if any(_number(_cell(row, column)) is None for column in checked_columns)
            )
            if missing:
                add(
                    "source_missing_values",
                    "warning",
                    f"has {missing} of {len(rows)} rows with missing or non-numeric "
                    f"values in {names}; the chart must not silently drop or "
                    "interpolate them.",
                    "dataset_id",
                    [dataset_id],
                )

        if y_column is not None:
            y_values = [
                number
                for number in (_number(_cell(row, y_column)) for row in rows)
                if number is not None
            ]
            if (
                y_values
                and all(number > 0 for number in y_values)
                and max(y_values) / min(y_values) > 1000
            ):
                add(
                    "source_scale_wide",
                    "info",
                    f'plots y column "{y_column}" whose values span more than three '
                    "orders of magnitude; a linear axis may hide small values.",
                    "y",
                    [dataset_id],
                )

        if params.get("fit") == "saturating" and x_column is not None:
            if any(
                (number := _number(_cell(row, x_column))) is not None and number < 0 for row in rows
            ):
                add(
                    "source_fit_domain",
                    "warning",
                    f'uses a saturating fit on x column "{x_column}" although some '
                    "values are negative; check the fit domain.",
                    "fit",
                    [dataset_id],
                )

        group_by = params.get("group_by")
        excluded = {x_column, y_column, *categorical_roles, *numeric_roles}
        if band_columns:
            excluded.update(band_columns)
        if isinstance(group_by, str):
            excluded.add(group_by)
        scene_filter = _filter_column(params.get("filter"))
        if scene_filter is not None:
            excluded.add(scene_filter)
        anchor_filter = dataset.source.row_filter
        anchor_column = anchor_filter.column if anchor_filter is not None else None

        for column in columns:
            if column in excluded or column == anchor_column:
                continue
            seen: set[str] = set()
            numeric = False
            for row in rows:
                value = _cell(row, column)
                if not value:
                    continue
                if _number(value) is None:
                    seen.add(value)
                else:
                    numeric = True
                    break
            if numeric or not 2 <= len(seen) <= 20:
                continue
            shown = sorted(seen)[:5]
            labels = ", ".join(shown)
            if len(seen) > len(shown):
                labels += ", …"
            add(
                "source_conditions_mixed",
                "warning",
                f"draws rows from different {column} values ({labels}) as one series; "
                "group or filter by it.",
                "group_by",
                [dataset_id],
            )

        if figure_links:
            for source in scene.sources:
                figure_id = source.evidence_id
                linked = figure_links.get(figure_id)
                if linked is None or linked == dataset_id:
                    continue
                add(
                    "source_conflict_figure_dataset",
                    "warning",
                    f"shows figure {figure_id} but plots dataset {dataset_id}; "
                    f"intake linked {figure_id} to {linked}.",
                    "dataset_id",
                    [figure_id, dataset_id, linked],
                )

    return issues
