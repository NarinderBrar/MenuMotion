"""PostgreSQL queue primitives; every mutation locks project before job."""

import hashlib
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

LEASE_SECONDS = 30
TOKEN_SECONDS = 300


class JobConflict(Exception):
    pass


class InvalidToken(Exception):
    pass


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Queue:
    def __init__(self, database_url: str):
        self.database_url = database_url

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        with psycopg.connect(self.database_url, connect_timeout=3, row_factory=dict_row) as conn:
            yield conn

    @staticmethod
    def project(conn: psycopg.Connection[dict[str, Any]], project_id: UUID) -> dict[str, Any]:
        row = conn.execute(
            "SELECT * FROM projects WHERE id = %s FOR UPDATE", (project_id,)
        ).fetchone()
        if row is None or row["status"] == "deleting":
            raise JobConflict("Project is unavailable")
        return row

    def enqueue(
        self,
        conn: psycopg.Connection[dict[str, Any]],
        project_id: UUID,
        *,
        key: str,
        spec: dict[str, Any],
        pool: str = "cpu",
        kind: str = "synthetic_probe",
        expected_status: str | None = None,
        next_status: str | None = None,
        max_attempts: int = 3,
        timeout_seconds: int = 300,
    ) -> dict[str, Any]:
        """Caller owns transaction, so job/state either both commit or both roll back."""
        project = self.project(conn, project_id)
        operation = conn.execute(
            "SELECT payload FROM project_events WHERE project_id=%s "
            "AND event_type='operation.control' ORDER BY sequence DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        if operation and operation["payload"].get("cancelled"):
            raise JobConflict("Operation cancelled. Resume before starting more work.")
        # Synthetic fixtures and published papers only (migration 026).
        if not (project["is_fixture"] or project.get("is_published")):
            raise JobConflict("Only synthetic or published-paper jobs are enabled")
        previous = conn.execute(
            "SELECT * FROM jobs WHERE project_id = %s AND idempotency_key = %s", (project_id, key)
        ).fetchone()
        if previous is not None:
            if (
                previous["spec"] != spec
                or previous["kind"] != kind
                or previous["pool"] != pool
                or previous["max_attempts"] != max_attempts
                or previous["timeout_seconds"] != timeout_seconds
            ):
                raise JobConflict("Idempotency key was used for different work")
            return previous
        if not 1 <= timeout_seconds <= 3600 or not 1 <= max_attempts <= 5:
            raise JobConflict("Invalid retry or deadline limit")
        if expected_status is not None:
            if project["status"] != expected_status or next_status is None:
                raise JobConflict("Project state changed")
            conn.execute("UPDATE projects SET status = %s WHERE id = %s", (next_status, project_id))
        row = conn.execute(
            "INSERT INTO jobs (id, project_id, revision, kind, pool, spec, idempotency_key, "
            "max_attempts, deadline, target_revision, timeout_seconds) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,"
            "clock_timestamp() + %s * interval '1 second',%s,%s) RETURNING *",
            (
                uuid4(),
                project_id,
                project["job_revision"] or None,
                kind,
                pool,
                Jsonb(spec),
                key,
                max_attempts,
                timeout_seconds,
                project["job_revision"],
                timeout_seconds,
            ),
        ).fetchone()
        assert row is not None
        return row

    def session(self, pool: str, project_id: UUID | None = None) -> str:
        token = secrets.token_urlsafe(32)
        with self.connection() as conn:
            conn.execute("DELETE FROM worker_sessions WHERE expires_at <= clock_timestamp()")
            conn.execute(
                "INSERT INTO worker_sessions (token_hash,pool,expires_at,project_id) "
                "VALUES (%s,%s,clock_timestamp() + interval '5 minutes',%s)",
                (digest(token), pool, project_id),
            )
        return token

    def lease(self, session_token: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            session = conn.execute(
                "SELECT pool,project_id FROM worker_sessions WHERE token_hash = %s "
                "AND expires_at > clock_timestamp()",
                (digest(session_token),),
            ).fetchone()
            if session is None:
                raise InvalidToken("Worker session is invalid or expired")
            # Project lock precedes child locks, including in deletion and completion.
            project = conn.execute(
                "SELECT p.* FROM projects p WHERE p.status <> 'deleting' "
                "AND (%s::uuid IS NULL OR p.id=%s) AND EXISTS "
                "(SELECT 1 FROM jobs j WHERE j.project_id = p.id AND j.pool = %s AND "
                "j.status = 'queued' AND j.available_at <= clock_timestamp()) "
                "ORDER BY p.created_at FOR UPDATE OF p SKIP LOCKED LIMIT 1",
                (session["project_id"], session["project_id"], session["pool"]),
            ).fetchone()
            if project is None:
                return None
            jobs = conn.execute(
                "SELECT * FROM jobs WHERE project_id = %s AND pool = %s "
                "AND status = 'queued' AND available_at <= clock_timestamp() "
                "ORDER BY created_at, id FOR UPDATE SKIP LOCKED",
                (project["id"], session["pool"]),
            ).fetchall()
            for job in jobs:
                now = conn.execute("SELECT clock_timestamp() AS now").fetchone()
                assert now is not None
                if (job["attempt_count"] > 0 and job["deadline"] <= now["now"]) or job[
                    "target_revision"
                ] != project["job_revision"]:
                    conn.execute(
                        "UPDATE jobs SET status = 'failed', error = 'Deadline or revision changed' "
                        "WHERE id = %s",
                        (job["id"],),
                    )
                    continue
                # Queue wait is unbounded: the processing budget starts when a
                # worker first claims the job and is shared by all retries.
                if job["attempt_count"] == 0:
                    started = conn.execute(
                        "UPDATE jobs SET deadline=clock_timestamp()+"
                        "timeout_seconds * interval '1 second' WHERE id=%s RETURNING *",
                        (job["id"],),
                    ).fetchone()
                    assert started is not None
                    job = started
                token, attempt_id = secrets.token_urlsafe(32), uuid4()
                key = f"projects/{project['id']}/attempts/{job['id']}/{attempt_id}/output.json"
                row = conn.execute(
                    "UPDATE jobs SET status='leased', attempt_count=attempt_count+1, "
                    "current_attempt_id=%s, progress=NULL, lease_until=least(deadline,"
                    "clock_timestamp()+interval '30 seconds') "
                    "WHERE id=%s RETURNING *",
                    (attempt_id, job["id"]),
                ).fetchone()
                assert row is not None
                conn.execute(
                    "INSERT INTO job_attempts (id,project_id,job_id,attempt,status,token_hash,"
                    "token_expires_at,staging_key) VALUES (%s,%s,%s,%s,'leased',%s,"
                    "least(%s,clock_timestamp()+interval '5 minutes'),%s)",
                    (
                        attempt_id,
                        project["id"],
                        job["id"],
                        row["attempt_count"],
                        digest(token),
                        row["deadline"],
                        key,
                    ),
                )
                return {**row, "token": token, "attempt_id": attempt_id, "staging_key": key}
            return None

    def locked_attempt(
        self, conn: psycopg.Connection[dict[str, Any]], job_id: UUID, token: str
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        identity = conn.execute("SELECT project_id FROM jobs WHERE id=%s", (job_id,)).fetchone()
        if identity is None:
            raise InvalidToken("Unknown job token")
        project = self.project(conn, identity["project_id"])
        job = conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone()
        attempt = conn.execute(
            "SELECT * FROM job_attempts WHERE job_id=%s AND token_hash=%s", (job_id, digest(token))
        ).fetchone()
        if attempt is None:
            raise InvalidToken("Unknown job token")
        now = conn.execute("SELECT clock_timestamp() AS now").fetchone()
        assert now is not None and job is not None
        if (
            job["status"] != "leased"
            or job["current_attempt_id"] != attempt["id"]
            or job["lease_until"] <= now["now"]
            or job["deadline"] <= now["now"]
            or attempt["token_expires_at"] <= now["now"]
            or job["target_revision"] != project["job_revision"]
        ):
            raise JobConflict("Attempt is stale, cancelled or expired")
        return job, attempt

    def heartbeat(self, job_id: UUID, token: str, progress: str | None = None) -> datetime:
        """Extend the lease; `progress`, when given, replaces the job's one-line status."""
        with self.connection() as conn:
            job, attempt = self.locked_attempt(conn, job_id, token)
            # Renew only a still-live, fenced attempt. Long compositions can exceed
            # five minutes; the job deadline remains the absolute upper bound.
            renewed = conn.execute(
                "UPDATE job_attempts SET token_expires_at=least(%s,clock_timestamp()+"
                "interval '5 minutes') WHERE id=%s RETURNING token_expires_at",
                (job["deadline"], attempt["id"]),
            ).fetchone()
            assert renewed is not None
            row = conn.execute(
                "UPDATE jobs SET lease_until=least(deadline,%s,clock_timestamp()+"
                "interval '30 seconds'),progress=coalesce(%s,progress) "
                "WHERE id=%s RETURNING lease_until",
                (renewed["token_expires_at"], progress, job["id"]),
            ).fetchone()
            assert row is not None
            return row["lease_until"]  # type: ignore[no-any-return]

    @staticmethod
    def end_attempt(
        conn: psycopg.Connection[dict[str, Any]],
        job: dict[str, Any],
        status: str,
        error: str | None = None,
    ) -> None:
        conn.execute(
            "UPDATE job_attempts SET status=%s,finished_at=clock_timestamp(),error=%s "
            "WHERE id=%s AND status='leased'",
            (status, error, job["current_attempt_id"]),
        )

    def fail(self, job_id: UUID, token: str) -> None:
        with self.connection() as conn:
            job, _ = self.locked_attempt(conn, job_id, token)
            self.retry(conn, job, "failed", "Worker reported failure")

    def retry(
        self,
        conn: psycopg.Connection[dict[str, Any]],
        job: dict[str, Any],
        attempt_status: str,
        error: str,
    ) -> None:
        self.end_attempt(conn, job, attempt_status, error)
        row = conn.execute("SELECT clock_timestamp() AS now").fetchone()
        assert row is not None
        retry = job["attempt_count"] < job["max_attempts"] and job["deadline"] > row["now"]
        delay = min(60, 2 ** job["attempt_count"])
        conn.execute(
            "UPDATE jobs SET status=%s, lease_until=NULL, current_attempt_id=NULL, "
            "available_at=clock_timestamp()+%s * interval '1 second',error=%s WHERE id=%s",
            ("queued" if retry else "failed", delay, error, job["id"]),
        )

    def cancel(self, project_id: UUID, job_id: UUID, owner_id: UUID) -> None:
        with self.connection() as conn:
            project = self.project(conn, project_id)
            if project["owner_id"] != owner_id:
                raise JobConflict("Project is unavailable")
            job = conn.execute(
                "SELECT * FROM jobs WHERE id=%s AND project_id=%s FOR UPDATE", (job_id, project_id)
            ).fetchone()
            if job is None:
                raise JobConflict("Job is unavailable")
            if job["status"] in {"succeeded", "failed", "cancelled"}:
                return
            self.end_attempt(conn, job, "cancelled")
            conn.execute(
                "UPDATE jobs SET status='cancelled',lease_until=NULL WHERE id=%s", (job_id,)
            )

    def sweep(self) -> int:
        changed = 0
        with self.connection() as conn:
            projects = conn.execute(
                "SELECT p.* FROM projects p WHERE p.status <> 'deleting' AND EXISTS "
                "(SELECT 1 FROM jobs j WHERE j.project_id=p.id AND j.status IN ('queued','leased') "
                "AND ((j.attempt_count > 0 AND j.deadline <= clock_timestamp()) "
                "OR j.lease_until <= clock_timestamp() "
                "OR j.target_revision <> p.job_revision)) FOR UPDATE OF p SKIP LOCKED LIMIT 100"
            ).fetchall()
            for project in projects:
                jobs = conn.execute(
                    "SELECT * FROM jobs WHERE project_id=%s AND status IN ('queued','leased') "
                    "AND ((attempt_count>0 AND deadline<=clock_timestamp()) "
                    "OR lease_until<=clock_timestamp() "
                    "OR target_revision<>%s) FOR UPDATE SKIP LOCKED",
                    (project["id"], project["job_revision"]),
                ).fetchall()
                for job in jobs:
                    if job["target_revision"] != project["job_revision"]:
                        self.end_attempt(conn, job, "cancelled", "Revision superseded")
                        conn.execute(
                            "UPDATE jobs SET status='cancelled',lease_until=NULL,"
                            "error='Revision superseded' WHERE id=%s",
                            (job["id"],),
                        )
                    elif job["status"] == "leased":
                        self.retry(conn, job, "expired", "Worker lease expired")
                    else:
                        conn.execute(
                            "UPDATE jobs SET status='failed',error='Deadline exceeded' WHERE id=%s",
                            (job["id"],),
                        )
                    changed += 1
        return changed
