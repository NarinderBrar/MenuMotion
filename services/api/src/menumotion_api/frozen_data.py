"""Checksum-verified, bounded reads of frozen CSV sources (shared by planner and results)."""

import csv
import hashlib
import io
from collections.abc import Callable
from typing import Any
from uuid import UUID

from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_specs.models import DatasetEvidence

MAX_CSV_BYTES = 32 * 1024 * 1024
MAX_CSV_ROWS = 50_000


def frozen_rows(
    conn: Any, store: ProjectStore, project_id: UUID, inputs: dict[str, Any]
) -> Callable[[str], list[dict[str, str]]]:
    datasets = {item.id: item for item in inputs["pack"].items if isinstance(item, DatasetEvidence)}
    sources = {source["sha256"]: source for source in inputs["sources"]}

    tables: dict[str, list[dict[str, str]]] | None = None

    def table_rows(digest: str) -> list[dict[str, str]] | None:
        nonlocal tables
        if tables is None:
            from menumotion_api.evidence.table_datasets import table_datasets

            tables = {
                table.dataset.source.dataset_hash: table.rows
                for table in table_datasets(inputs["sources"])
            }
        return tables.get(digest)

    def rows_for(dataset_id: str) -> list[dict[str, str]]:
        digest = datasets[dataset_id].source.dataset_hash
        source = sources.get(digest)
        if source is None:
            # A verified paper table: its hash covers the rebuilt CSV bytes.
            rebuilt = table_rows(digest)
            if rebuilt is not None:
                return dataset_rows(datasets[dataset_id], [dict(row) for row in rebuilt])
            raise ProjectConflict("Dataset is not bound to a frozen source")
        row = conn.execute(
            "SELECT a.object_key,a.sha256,a.size_bytes FROM source_items s "
            "JOIN artifacts a ON a.project_id=s.project_id AND a.id=s.artifact_id "
            "WHERE s.project_id=%s AND s.id=%s AND s.snapshot_id=%s",
            (project_id, UUID(source["source_id"]), inputs["intake"]["snapshot_id"]),
        ).fetchone()
        if row is None or row["sha256"] != digest:
            raise ProjectConflict("Frozen dataset artifact is unavailable")
        if row["size_bytes"] > MAX_CSV_BYTES:
            raise ProjectConflict("Numeric check CSV exceeds 32 MiB")
        response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
        try:
            raw = response.read(MAX_CSV_BYTES + 1)
        finally:
            response.close()
            response.release_conn()
        if len(raw) > MAX_CSV_BYTES or "sha256:" + hashlib.sha256(raw).hexdigest() != digest:
            raise ProjectConflict("Frozen dataset size or checksum differs")
        try:
            reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
            rows: list[dict[str, str]] = []
            for parsed in reader:
                if len(rows) >= MAX_CSV_ROWS:
                    raise ProjectConflict("Numeric check CSV exceeds 50000 rows")
                if any(key is None or not isinstance(value, str) for key, value in parsed.items()):
                    raise ProjectConflict("Frozen dataset has inconsistent CSV columns")
                rows.append(parsed)
            return dataset_rows(datasets[dataset_id], rows)
        except (UnicodeError, csv.Error) as error:
            raise ProjectConflict("Frozen dataset is not valid UTF-8 CSV") from error

    return rows_for


def dataset_rows(dataset: DatasetEvidence, rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Apply a dataset's row filter (one file may hold measured and interpolated rows)
    and keep only the dataset's own columns, so the filter column never leaks in."""
    anchor = dataset.source
    if anchor.row_filter is not None:
        keep = set(anchor.row_filter.values)
        column = anchor.row_filter.column
        if rows and column not in rows[0]:
            raise ProjectConflict("Dataset row filter names a column the file lacks")
        rows = [row for row in rows if row.get(column) in keep]
        if not rows:
            raise ProjectConflict("Dataset row filter keeps no rows")
    return [{name: row[name] for name in anchor.columns} for row in rows]
