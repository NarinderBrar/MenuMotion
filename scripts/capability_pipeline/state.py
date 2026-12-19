"""Local SQLite state store for resumable Phase D pipeline work.

The application database is never touched. CSV artifacts are exports only; all
scheduling reads and writes go through the transactional tables below.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.capability_pipeline.contracts import (
    CONTRACT_VERSION,
    AssessmentOutcome,
    AttemptState,
    ExtractionState,
    IdentityState,
    ReviewState,
    TaskState,
)


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass(frozen=True)
class PaperRow:
    run_id: str
    paper_id: str
    batch: str
    collection_id: str
    domain: str
    title: str
    pdf_path: str
    expected_sha256: str
    observed_sha256: str
    role: str
    identity_status: IdentityState
    extraction_status: ExtractionState
    assessment_status: AssessmentOutcome = AssessmentOutcome.PENDING
    implementation_status: TaskState = TaskState.PROPOSED
    verification_status: str = "not_started"
    review_status: ReviewState = ReviewState.PENDING
    evidence_path: str = ""
    last_error: str = ""
    updated_at: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "paper_id": self.paper_id,
            "batch": self.batch,
            "collection_id": self.collection_id,
            "domain": self.domain,
            "title": self.title,
            "pdf_path": self.pdf_path,
            "expected_sha256": self.expected_sha256,
            "observed_sha256": self.observed_sha256,
            "role": self.role,
            "identity": str(self.identity_status),
            "extraction": str(self.extraction_status),
            "assessment": str(self.assessment_status),
            "implementation": str(self.implementation_status),
            "verification": self.verification_status,
            "review": str(self.review_status),
            "evidence_path": self.evidence_path,
            "last_error": self.last_error,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class TaskRow:
    run_id: str
    task_id: str
    fingerprint: str
    gap_key: str
    dependent_papers: tuple[str, ...]
    benchmark_paths: tuple[str, ...]
    benchmark_hashes: tuple[str, ...]
    allowed_changes: tuple[str, ...]
    input_contract: tuple[str, ...]
    acceptance: tuple[str, ...]
    status: TaskState
    attempt_count: int = 0
    lease_owner: str = ""
    lease_until: str = ""
    handoff_path: str = ""
    last_error: str = ""
    created_at: str = ""
    updated_at: str = ""
    ladder_target: str = "verified"

    def as_dict(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "ladder_target": self.ladder_target,
            "fingerprint": self.fingerprint,
            "gap_key": self.gap_key,
            "dependent_papers": list(self.dependent_papers),
            "benchmark_paths": list(self.benchmark_paths),
            "benchmark_hashes": list(self.benchmark_hashes),
            "status": str(self.status),
            "attempt_count": self.attempt_count,
            "lease_owner": self.lease_owner,
            "lease_until": self.lease_until,
            "last_error": self.last_error,
        }


@dataclass(frozen=True)
class AttemptRow:
    run_id: str
    attempt_id: str
    task_id: str
    runner: str
    provider: str
    status: AttemptState
    baseline_revision: str = ""
    baseline_hash: str = ""
    diff_hash: str = ""
    checkout_path: str = ""
    started_at: str = ""
    finished_at: str = ""
    result_path: str = ""
    usage_path: str = ""
    error: str = ""
    repair_of: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "attempt_id": self.attempt_id,
            "task_id": self.task_id,
            "runner": self.runner,
            "provider": self.provider,
            "status": str(self.status),
            "baseline_hash": self.baseline_hash,
            "diff_hash": self.diff_hash,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "repair_of": self.repair_of,
        }


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    config TEXT NOT NULL,
    catalog_digest TEXT NOT NULL,
    schema_version TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS papers (
    run_id TEXT NOT NULL,
    paper_id TEXT NOT NULL,
    batch TEXT NOT NULL,
    collection_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    title TEXT NOT NULL,
    pdf_path TEXT NOT NULL,
    expected_sha256 TEXT NOT NULL,
    observed_sha256 TEXT NOT NULL,
    role TEXT NOT NULL,
    identity_status TEXT NOT NULL,
    extraction_status TEXT NOT NULL,
    assessment_status TEXT NOT NULL,
    implementation_status TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    review_status TEXT NOT NULL,
    evidence_path TEXT NOT NULL,
    last_error TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, paper_id)
);
CREATE TABLE IF NOT EXISTS sources (
    run_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    paper_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (run_id, source_id)
);
CREATE TABLE IF NOT EXISTS assessments (
    run_id TEXT NOT NULL,
    assessment_id TEXT NOT NULL,
    paper_id TEXT NOT NULL,
    cache_key TEXT NOT NULL,
    payload_path TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, assessment_id),
    UNIQUE (run_id, paper_id, cache_key)
);
CREATE TABLE IF NOT EXISTS tasks (
    run_id TEXT NOT NULL,
    task_id TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    gap_key TEXT NOT NULL,
    dependent_papers TEXT NOT NULL,
    benchmark_paths TEXT NOT NULL,
    benchmark_hashes TEXT NOT NULL,
    allowed_changes TEXT NOT NULL,
    input_contract TEXT NOT NULL,
    acceptance TEXT NOT NULL,
    status TEXT NOT NULL,
    attempt_count INTEGER NOT NULL,
    lease_owner TEXT NOT NULL,
    lease_until TEXT NOT NULL,
    handoff_path TEXT NOT NULL,
    last_error TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    ladder_target TEXT NOT NULL DEFAULT 'verified',
    UNIQUE (run_id, fingerprint)
);
CREATE TABLE IF NOT EXISTS attempts (
    run_id TEXT NOT NULL,
    attempt_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    runner TEXT NOT NULL,
    provider TEXT NOT NULL,
    status TEXT NOT NULL,
    baseline_revision TEXT NOT NULL,
    baseline_hash TEXT NOT NULL,
    diff_hash TEXT NOT NULL,
    checkout_path TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    result_path TEXT NOT NULL,
    usage_path TEXT NOT NULL,
    error TEXT NOT NULL,
    repair_of TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS verifications (
    run_id TEXT NOT NULL,
    verification_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    dependencies_hash TEXT NOT NULL,
    payload_path TEXT NOT NULL,
    stale INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    run_id TEXT NOT NULL,
    review_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    rationale TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pointers (
    run_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, kind)
);
CREATE TABLE IF NOT EXISTS events (
    run_id TEXT NOT NULL,
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class StateError(RuntimeError):
    """An invalid transition or ambiguous state was requested."""


class StateStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Databases created before the template ladder lack this column.
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(tasks)")}
            if "ladder_target" not in columns:
                conn.execute(
                    "ALTER TABLE tasks ADD COLUMN ladder_target TEXT NOT NULL DEFAULT 'verified'"
                )

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self, run_id: str, config: dict[str, object], catalog_digest: str) -> None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT config, catalog_digest FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            encoded = json.dumps(config, sort_keys=True)
            if row is None:
                conn.execute(
                    "INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
                    (run_id, utc_now(), encoded, catalog_digest, CONTRACT_VERSION),
                )
                return
            stored = json.loads(row["config"])
            if isinstance(stored, dict):
                # Limits are per-invocation settings, not run identity.
                stored.pop("limits", None)
            if json.dumps(stored, sort_keys=True) != encoded:
                raise StateError("Run configuration changed; choose a new --run-id")
            if row["catalog_digest"] != catalog_digest:
                conn.execute(
                    "UPDATE runs SET catalog_digest = ? WHERE run_id = ?",
                    (catalog_digest, run_id),
                )
                conn.execute(
                    "INSERT INTO events (run_id, kind, payload, created_at) VALUES (?, ?, ?, ?)",
                    (
                        run_id,
                        "catalog_changed",
                        json.dumps({"digest": catalog_digest}, sort_keys=True),
                        utc_now(),
                    ),
                )

    def config(self, run_id: str) -> dict[str, object]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT config, catalog_digest FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise StateError(f"Unknown run: {run_id}")
        result = json.loads(row["config"])
        assert isinstance(result, dict)
        result["catalog_digest"] = row["catalog_digest"]
        return result

    def set_pointer(self, run_id: str, kind: str, path: str) -> None:
        """Record the current artifact for a stage; never inferred from file mtimes."""
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO pointers VALUES (?, ?, ?, ?)
                   ON CONFLICT(run_id, kind) DO UPDATE SET
                     path=excluded.path, updated_at=excluded.updated_at""",
                (run_id, kind, path, utc_now()),
            )

    def pointer(self, run_id: str, kind: str) -> str:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT path FROM pointers WHERE run_id=? AND kind=?", (run_id, kind)
            ).fetchone()
        return str(row["path"]) if row is not None else ""

    def event(self, run_id: str, kind: str, payload: dict[str, object]) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO events (run_id, kind, payload, created_at) VALUES (?, ?, ?, ?)",
                (run_id, kind, json.dumps(payload, sort_keys=True), utc_now()),
            )

    def upsert_paper(self, paper: PaperRow) -> None:
        values = (
            paper.run_id,
            paper.paper_id,
            paper.batch,
            paper.collection_id,
            paper.domain,
            paper.title,
            paper.pdf_path,
            paper.expected_sha256,
            paper.observed_sha256,
            paper.role,
            str(paper.identity_status),
            str(paper.extraction_status),
            str(paper.assessment_status),
            str(paper.implementation_status),
            paper.verification_status,
            str(paper.review_status),
            paper.evidence_path,
            paper.last_error,
            paper.updated_at or utc_now(),
        )
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO papers VALUES
                   (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(run_id, paper_id) DO UPDATE SET
                     identity_status=excluded.identity_status,
                     extraction_status=excluded.extraction_status,
                     evidence_path=excluded.evidence_path,
                     observed_sha256=excluded.observed_sha256,
                     last_error=CASE WHEN excluded.last_error <> '' THEN excluded.last_error
                                     ELSE papers.last_error END,
                     updated_at=excluded.updated_at""",
                values,
            )

    def set_paper_status(
        self,
        run_id: str,
        paper_id: str,
        *,
        assessment: AssessmentOutcome | None = None,
        implementation: TaskState | None = None,
        verification: str | None = None,
        review: ReviewState | None = None,
        error: str | None = None,
    ) -> None:
        assignments: list[str] = []
        values: list[object] = []
        for column, value in (
            ("assessment_status", assessment),
            ("implementation_status", implementation),
            ("verification_status", verification),
            ("review_status", review),
        ):
            if value is not None:
                assignments.append(f"{column} = ?")
                values.append(str(value))
        if error is not None:
            assignments.append("last_error = ?")
            values.append(error)
        assignments.append("updated_at = ?")
        values.append(utc_now())
        values.extend([run_id, paper_id])
        with self.connect() as conn:
            conn.execute(
                f"UPDATE papers SET {', '.join(assignments)} WHERE run_id = ? AND paper_id = ?",
                values,
            )

    def paper(self, run_id: str, paper_id: str) -> PaperRow | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM papers WHERE run_id = ? AND paper_id = ?", (run_id, paper_id)
            ).fetchone()
        return _paper_row(row) if row is not None else None

    def papers(self, run_id: str) -> list[PaperRow]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM papers WHERE run_id = ? ORDER BY batch, paper_id", (run_id,)
            ).fetchall()
        return [_paper_row(row) for row in rows]

    def upsert_source(
        self, run_id: str, source_id: str, paper_id: str, payload: dict[str, object]
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO sources VALUES (?, ?, ?, ?)
                   ON CONFLICT(run_id, source_id) DO UPDATE SET payload=excluded.payload""",
                (run_id, source_id, paper_id, json.dumps(payload, sort_keys=True)),
            )

    def sources(self, run_id: str) -> list[dict[str, object]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM sources WHERE run_id = ? ORDER BY source_id", (run_id,)
            ).fetchall()
        result: list[dict[str, object]] = []
        for row in rows:
            item = json.loads(row["payload"])
            if isinstance(item, dict):
                result.append(item)
        return result

    def assessment_for(self, run_id: str, paper_id: str, cache_key: str) -> str:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload_path FROM assessments "
                "WHERE run_id=? AND paper_id=? AND cache_key=?",
                (run_id, paper_id, cache_key),
            ).fetchone()
        return str(row["payload_path"]) if row is not None else ""

    def assessment_records(self, run_id: str) -> list[dict[str, str]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT paper_id, payload_path, outcome, cache_key FROM assessments "
                "WHERE run_id=? ORDER BY paper_id, created_at",
                (run_id,),
            ).fetchall()
        return [
            {
                "paper_id": str(row["paper_id"]),
                "payload_path": str(row["payload_path"]),
                "outcome": str(row["outcome"]),
                "cache_key": str(row["cache_key"]),
            }
            for row in rows
        ]

    def record_assessment(
        self,
        run_id: str,
        assessment_id: str,
        paper_id: str,
        cache_key: str,
        payload_path: str,
        outcome: AssessmentOutcome,
    ) -> bool:
        """Return True when this is a new assessment; old keys remain for audit."""
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM assessments WHERE run_id=? AND paper_id=? AND cache_key=?",
                (run_id, paper_id, cache_key),
            ).fetchone()
            if existing is not None:
                return False
            conn.execute(
                "INSERT INTO assessments VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, assessment_id, paper_id, cache_key, payload_path, str(outcome), utc_now()),
            )
            conn.execute(
                "UPDATE papers SET assessment_status=?, updated_at=? WHERE run_id=? AND paper_id=?",
                (str(outcome), utc_now(), run_id, paper_id),
            )
        return True

    def mark_assessments_stale(
        self, run_id: str, paper_ids: set[str], gap_keys: set[str] | None = None
    ) -> None:
        now = utc_now()
        with self.connect() as conn:
            if paper_ids:
                placeholders = ",".join("?" for _ in paper_ids)
                conn.execute(
                    f"UPDATE papers SET assessment_status=?, updated_at=? "
                    f"WHERE run_id=? AND paper_id IN ({placeholders})",
                    (str(AssessmentOutcome.STALE), now, run_id, *sorted(paper_ids)),
                )
            keys = gap_keys or set()
            if keys:
                placeholders = ",".join("?" for _ in keys)
                conn.execute(
                    f"UPDATE tasks SET status=?, updated_at=? WHERE run_id=? AND gap_key IN "
                    f"({placeholders}) AND status IN ('proposed','benchmark_ready','ready')",
                    (str(TaskState.STALE), now, run_id, *sorted(keys)),
                )

    def upsert_task(self, task: TaskRow) -> str:
        """Insert a task by fingerprint; return the existing id when deduplicated."""
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT task_id FROM tasks WHERE run_id=? AND fingerprint=?",
                (task.run_id, task.fingerprint),
            ).fetchone()
            if existing is not None:
                return str(existing["task_id"])
            conn.execute(
                """INSERT INTO tasks (run_id, task_id, fingerprint, gap_key, dependent_papers,
                   benchmark_paths, benchmark_hashes, allowed_changes, input_contract,
                   acceptance, status, attempt_count, lease_owner, lease_until, handoff_path,
                   last_error, created_at, updated_at, ladder_target)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    task.run_id,
                    task.task_id,
                    task.fingerprint,
                    task.gap_key,
                    json.dumps(list(task.dependent_papers), sort_keys=True),
                    json.dumps(list(task.benchmark_paths), sort_keys=True),
                    json.dumps(list(task.benchmark_hashes), sort_keys=True),
                    json.dumps(list(task.allowed_changes), sort_keys=True),
                    json.dumps(list(task.input_contract), sort_keys=True),
                    json.dumps(list(task.acceptance), sort_keys=True),
                    str(task.status),
                    task.attempt_count,
                    task.lease_owner,
                    task.lease_until,
                    task.handoff_path,
                    task.last_error,
                    task.created_at or utc_now(),
                    task.updated_at or utc_now(),
                    task.ladder_target,
                ),
            )
        return task.task_id

    def set_task_handoff(self, run_id: str, task_id: str, handoff_path: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE tasks SET handoff_path=?, updated_at=? WHERE run_id=? AND task_id=?",
                (handoff_path, utc_now(), run_id, task_id),
            )

    def set_task_status(
        self, run_id: str, task_id: str, status: TaskState, error: str = ""
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE tasks SET status=?, last_error=?, updated_at=? "
                "WHERE run_id=? AND task_id=?",
                (str(status), error, utc_now(), run_id, task_id),
            )

    def task(self, run_id: str, task_id: str) -> TaskRow | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE run_id=? AND task_id=?", (run_id, task_id)
            ).fetchone()
        return _task_row(row) if row is not None else None

    def tasks(self, run_id: str) -> list[TaskRow]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE run_id=? ORDER BY task_id", (run_id,)
            ).fetchall()
        return [_task_row(row) for row in rows]

    def acquire_lease(
        self, run_id: str, task_id: str, owner: str, now: str, ttl_seconds: int
    ) -> bool:
        """Atomically claim a ready task. Expired leases are reconciled, not stolen."""
        expiry = (parse_time(now) + timedelta(seconds=ttl_seconds)).isoformat(timespec="seconds")
        with self.connect() as conn:
            row = conn.execute(
                "SELECT status, lease_owner, lease_until FROM tasks WHERE run_id=? AND task_id=?",
                (run_id, task_id),
            ).fetchone()
            if row is None or row["status"] != str(TaskState.READY):
                return False
            if (
                row["lease_owner"]
                and row["lease_until"]
                and parse_time(row["lease_until"]) > parse_time(now)
            ):
                return False
            cursor = conn.execute(
                """UPDATE tasks SET lease_owner=?, lease_until=?, status=?,
                   attempt_count=attempt_count+1, updated_at=?
                   WHERE run_id=? AND task_id=? AND status=?""",
                (owner, expiry, str(TaskState.RUNNING), now, run_id, task_id, str(TaskState.READY)),
            )
            return cursor.rowcount == 1

    def abort_lease(self, run_id: str, task_id: str, owner: str, error: str) -> None:
        """Undo a claim whose attempt never started; it does not consume an attempt."""
        with self.connect() as conn:
            conn.execute(
                """UPDATE tasks SET lease_owner='', lease_until='', status=?,
                   attempt_count=MAX(attempt_count-1, 0), last_error=?, updated_at=?
                   WHERE run_id=? AND task_id=? AND lease_owner=? AND status=?""",
                (
                    str(TaskState.READY),
                    error,
                    utc_now(),
                    run_id,
                    task_id,
                    owner,
                    str(TaskState.RUNNING),
                ),
            )

    def mark_tasks_stale(self, run_id: str, keep_task_ids: set[str]) -> list[str]:
        """Mark superseded, not-yet-started tasks stale; started work keeps its record."""
        stale: list[str] = []
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT task_id FROM tasks WHERE run_id=? AND status IN "
                "('proposed','benchmark_ready','ready')",
                (run_id,),
            ).fetchall()
            for row in rows:
                task_id = str(row["task_id"])
                if task_id in keep_task_ids:
                    continue
                conn.execute(
                    "UPDATE tasks SET status=?, last_error=?, updated_at=? "
                    "WHERE run_id=? AND task_id=?",
                    (
                        str(TaskState.STALE),
                        "superseded by a newer plan",
                        utc_now(),
                        run_id,
                        task_id,
                    ),
                )
                stale.append(task_id)
        return stale

    def release_lease(self, run_id: str, task_id: str, owner: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """UPDATE tasks SET lease_owner='', lease_until='', updated_at=?
                   WHERE run_id=? AND task_id=? AND lease_owner=?""",
                (utc_now(), run_id, task_id, owner),
            )

    def record_attempt(self, attempt: AttemptRow) -> None:
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    attempt.run_id,
                    attempt.attempt_id,
                    attempt.task_id,
                    attempt.runner,
                    attempt.provider,
                    str(attempt.status),
                    attempt.baseline_revision,
                    attempt.baseline_hash,
                    attempt.diff_hash,
                    attempt.checkout_path,
                    attempt.started_at,
                    attempt.finished_at,
                    attempt.result_path,
                    attempt.usage_path,
                    attempt.error,
                    attempt.repair_of,
                ),
            )

    def set_attempt_status(
        self, run_id: str, attempt_id: str, status: AttemptState, **fields: str
    ) -> None:
        allowed = {
            "finished_at",
            "result_path",
            "usage_path",
            "error",
            "diff_hash",
            "baseline_hash",
            "baseline_revision",
            "checkout_path",
        }
        updates: list[str] = []
        values: list[object] = []
        for key, value in fields.items():
            if key not in allowed:
                raise StateError(f"Unknown attempt field: {key}")
            updates.append(f"{key} = ?")
            values.append(value)
        updates.append("status = ?")
        values.append(str(status))
        values.extend([run_id, attempt_id])
        with self.connect() as conn:
            conn.execute(
                f"UPDATE attempts SET {', '.join(updates)} WHERE run_id=? AND attempt_id=?",
                values,
            )

    def attempt(self, run_id: str, attempt_id: str) -> AttemptRow | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM attempts WHERE run_id=? AND attempt_id=?", (run_id, attempt_id)
            ).fetchone()
        return _attempt_row(row) if row is not None else None

    def attempts(self, run_id: str, task_id: str = "") -> list[AttemptRow]:
        query = "SELECT * FROM attempts WHERE run_id=?"
        params: list[object] = [run_id]
        if task_id:
            query += " AND task_id=?"
            params.append(task_id)
        query += " ORDER BY started_at, attempt_id"
        with self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [_attempt_row(row) for row in rows]

    def record_verification(
        self,
        run_id: str,
        verification_id: str,
        task_id: str,
        attempt_id: str,
        dependencies_hash: str,
        payload_path: str,
        stale: bool,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO verifications VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    verification_id,
                    task_id,
                    attempt_id,
                    dependencies_hash,
                    payload_path,
                    int(stale),
                    utc_now(),
                ),
            )

    def mark_verifications_stale(self, run_id: str, task_id: str, current_dependencies: str) -> int:
        """Older verifications whose dependencies differ are stale; history is retained."""
        with self.connect() as conn:
            cursor = conn.execute(
                "UPDATE verifications SET stale=1 WHERE run_id=? AND task_id=? "
                "AND dependencies_hash<>? AND stale=0",
                (run_id, task_id, current_dependencies),
            )
            return int(cursor.rowcount)

    def verification_for_attempt(self, run_id: str, attempt_id: str) -> tuple[str, str] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT dependencies_hash, payload_path FROM verifications "
                "WHERE run_id=? AND attempt_id=? ORDER BY created_at DESC LIMIT 1",
                (run_id, attempt_id),
            ).fetchone()
        return (str(row["dependencies_hash"]), str(row["payload_path"])) if row else None

    def verifications(self, run_id: str) -> list[dict[str, object]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM verifications WHERE run_id=? ORDER BY created_at", (run_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def record_review(
        self,
        run_id: str,
        review_id: str,
        task_id: str,
        status: ReviewState,
        reviewer: str,
        rationale: str,
    ) -> None:
        if not reviewer.strip() or not rationale.strip():
            raise StateError("Review requires a reviewer identity and rationale")
        if status not in (ReviewState.ACCEPTED, ReviewState.CHANGES_REQUESTED):
            raise StateError("Review must be accepted or changes_requested")
        with self.connect() as conn:
            task = conn.execute(
                "SELECT status, dependent_papers FROM tasks WHERE run_id=? AND task_id=?",
                (run_id, task_id),
            ).fetchone()
            if task is None:
                raise StateError(f"Unknown task: {task_id}")
            if task["status"] == str(TaskState.ACCEPTED):
                raise StateError(f"Task {task_id} is already accepted")
            if task["status"] not in (
                str(TaskState.TECHNICALLY_VERIFIED),
                str(TaskState.AWAITING_REVIEW),
            ):
                raise StateError("A review requires independent technical verification first")
            conn.execute(
                "INSERT INTO reviews VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, review_id, task_id, str(status), reviewer, rationale, utc_now()),
            )
            final = (
                str(TaskState.ACCEPTED) if status == ReviewState.ACCEPTED else str(TaskState.FAILED)
            )
            note = "" if status == ReviewState.ACCEPTED else "changes requested by reviewer"
            conn.execute(
                "UPDATE tasks SET status=?, last_error=?, updated_at=? "
                "WHERE run_id=? AND task_id=?",
                (final, note, utc_now(), run_id, task_id),
            )
            conn.execute(
                "UPDATE papers SET review_status=?, updated_at=? WHERE run_id=? AND paper_id IN "
                "(SELECT json_each.value FROM json_each(?) AS json_each)",
                (str(status), utc_now(), run_id, str(task["dependent_papers"])),
            )

    def reviews(self, run_id: str) -> list[dict[str, object]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM reviews WHERE run_id=? ORDER BY created_at", (run_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def attempts_usage(self, run_id: str) -> list[dict[str, object]]:
        return [
            {"attempt": row.as_dict(), "usage_path": row.usage_path}
            for row in self.attempts(run_id)
        ]


def _paper_row(row: sqlite3.Row) -> PaperRow:
    return PaperRow(
        run_id=str(row["run_id"]),
        paper_id=str(row["paper_id"]),
        batch=str(row["batch"]),
        collection_id=str(row["collection_id"]),
        domain=str(row["domain"]),
        title=str(row["title"]),
        pdf_path=str(row["pdf_path"]),
        expected_sha256=str(row["expected_sha256"]),
        observed_sha256=str(row["observed_sha256"]),
        role=str(row["role"]),
        identity_status=IdentityState(str(row["identity_status"])),
        extraction_status=ExtractionState(str(row["extraction_status"])),
        assessment_status=AssessmentOutcome(str(row["assessment_status"])),
        implementation_status=TaskState(str(row["implementation_status"])),
        verification_status=str(row["verification_status"]),
        review_status=ReviewState(str(row["review_status"])),
        evidence_path=str(row["evidence_path"]),
        last_error=str(row["last_error"]),
        updated_at=str(row["updated_at"]),
    )


def _task_row(row: sqlite3.Row) -> TaskRow:
    return TaskRow(
        run_id=str(row["run_id"]),
        task_id=str(row["task_id"]),
        fingerprint=str(row["fingerprint"]),
        gap_key=str(row["gap_key"]),
        dependent_papers=tuple(json.loads(row["dependent_papers"])),
        benchmark_paths=tuple(json.loads(row["benchmark_paths"])),
        benchmark_hashes=tuple(json.loads(row["benchmark_hashes"])),
        allowed_changes=tuple(json.loads(row["allowed_changes"])),
        input_contract=tuple(json.loads(row["input_contract"])),
        acceptance=tuple(json.loads(row["acceptance"])),
        status=TaskState(str(row["status"])),
        attempt_count=int(row["attempt_count"]),
        lease_owner=str(row["lease_owner"]),
        lease_until=str(row["lease_until"]),
        handoff_path=str(row["handoff_path"]),
        last_error=str(row["last_error"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        ladder_target=str(row["ladder_target"]),
    )


def _attempt_row(row: sqlite3.Row) -> AttemptRow:
    return AttemptRow(
        run_id=str(row["run_id"]),
        attempt_id=str(row["attempt_id"]),
        task_id=str(row["task_id"]),
        runner=str(row["runner"]),
        provider=str(row["provider"]),
        status=AttemptState(str(row["status"])),
        baseline_revision=str(row["baseline_revision"]),
        baseline_hash=str(row["baseline_hash"]),
        diff_hash=str(row["diff_hash"]),
        checkout_path=str(row["checkout_path"]),
        started_at=str(row["started_at"]),
        finished_at=str(row["finished_at"]),
        result_path=str(row["result_path"]),
        usage_path=str(row["usage_path"]),
        error=str(row["error"]),
        repair_of=str(row["repair_of"]),
    )
