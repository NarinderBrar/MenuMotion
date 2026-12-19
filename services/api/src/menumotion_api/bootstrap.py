"""Apply ordered, checksummed SQL migrations and seed local infrastructure."""

import hashlib
import io
import os
import time
from pathlib import Path

import psycopg
from minio import Minio
from minio.error import S3Error
from urllib3.exceptions import HTTPError

from menumotion_api.config import Settings
from menumotion_api.storage import object_store


def migrate(database_url: str, directory: Path) -> None:
    with psycopg.connect(database_url) as connection:
        # Concurrent bootstrap invocations must not apply the same migration twice.
        connection.execute("SELECT pg_advisory_xact_lock(734923001)")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(name text PRIMARY KEY, checksum text NOT NULL, "
            "applied_at timestamptz NOT NULL DEFAULT now())"
        )
        for path in sorted(directory.glob("*.sql")):
            source = path.read_text()
            checksum = hashlib.sha256(source.encode()).hexdigest()
            row = connection.execute(
                "SELECT checksum FROM schema_migrations WHERE name = %s", (path.name,)
            ).fetchone()
            if row is not None:
                if row[0] != checksum:
                    raise ValueError(f"Applied migration changed: {path.name}")
                continue
            connection.execute(source)
            connection.execute(
                "INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)",
                (path.name, checksum),
            )
        connection.execute(
            "INSERT INTO local_profile (id, reviewer_name) VALUES (1, 'Local reviewer') "
            "ON CONFLICT (id) DO NOTHING"
        )


def wait_for_writable_storage(store: Minio, bucket: str) -> None:
    # A live master/S3 endpoint can precede the first writable volume allocation.
    deadline = time.monotonic() + 60
    key = ".menumotion/bootstrap-probe"
    content = b"MenuMotion local storage readiness"
    while True:
        try:
            store.put_object(bucket, key, io.BytesIO(content), len(content))
            store.remove_object(bucket, key)
            return
        except (S3Error, HTTPError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)


def main() -> None:
    settings = Settings.from_env()
    migrate(settings.database_url, Path(os.environ.get("MIGRATIONS_DIR", "infra/migrations")))
    store = object_store(settings)
    if not store.bucket_exists(settings.s3_bucket):
        store.make_bucket(settings.s3_bucket)
    wait_for_writable_storage(store, settings.s3_bucket)
    print("Database migrated, local profile seeded, private bucket writable.", flush=True)


if __name__ == "__main__":
    main()
