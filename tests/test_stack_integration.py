"""Opt-in checks against the running local stack: make integration."""

import io
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg
import pytest
from menumotion_api.bootstrap import migrate
from menumotion_api.config import Settings
from menumotion_api.profile import LOCAL_USER_ID, ProfileStore, ReviewerSetting
from menumotion_api.storage import object_store
from psycopg import sql
from psycopg.conninfo import make_conninfo

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1",
    reason="Run make integration with the local stack up",
)


def settings() -> Settings:
    return Settings(
        database_url="postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        s3_endpoint="127.0.0.1:9000",
        s3_access_key="menumotion-local",
        s3_secret_key="local-development-only",
        s3_bucket="menumotion-private",
    )


def test_api_reports_dependencies_ready() -> None:
    with urlopen("http://127.0.0.1:8000/health/ready", timeout=10) as response:
        assert response.status == 200


def test_running_service_ports_are_loopback_only() -> None:
    for service in ("api", "postgres", "object-store"):
        container = subprocess.check_output(
            ["docker", "compose", "ps", "-q", service], text=True
        ).strip()
        assert container, f"Missing running {service} container"
        ports = json.loads(
            subprocess.check_output(
                ["docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}", container],
                text=True,
            )
        )
        published = [binding for bindings in ports.values() if bindings for binding in bindings]
        assert published, f"No published host binding for {service}"
        assert all(binding["HostIp"] == "127.0.0.1" for binding in published)


def test_migration_replay_and_changed_migration_rejection() -> None:
    database_url = settings().database_url
    migrations = Path("infra/migrations")
    migrate(database_url, migrations)
    migrate(database_url, migrations)
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT count(*) FROM local_profile").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM schema_migrations").fetchone() == (
            len(list(migrations.glob("*.sql"))),
        )
    with TemporaryDirectory() as directory:
        Path(directory, "001_local_foundation.sql").write_text("SELECT 1;")
        with pytest.raises(ValueError, match="Applied migration changed"):
            migrate(database_url, Path(directory))


def test_private_object_roundtrip() -> None:
    config = settings()
    store = object_store(config)
    key = f"smoke/{uuid.uuid4()}.txt"
    content = b"MenuMotion private storage integration check"
    store.put_object(config.s3_bucket, key, io.BytesIO(content), len(content))
    try:
        response = store.get_object(config.s3_bucket, key)
        try:
            assert response.read() == content
        finally:
            response.close()
            response.release_conn()
        with pytest.raises(HTTPError) as error:
            urlopen(f"http://{config.s3_endpoint}/{config.s3_bucket}/{key}", timeout=5)
        assert error.value.code in (401, 403)
    finally:
        store.remove_object(config.s3_bucket, key)


def test_failed_migration_rolls_back() -> None:
    database_url = settings().database_url
    with TemporaryDirectory() as directory:
        Path(directory, "002_broken.sql").write_text(
            "CREATE TABLE migration_rollback_canary (id integer); SELECT 1 / 0;"
        )
        with pytest.raises(psycopg.errors.DivisionByZero):
            migrate(database_url, Path(directory))
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT to_regclass('migration_rollback_canary')").fetchone() == (
            None,
        )
        assert (
            connection.execute(
                "SELECT 1 FROM schema_migrations WHERE name = '002_broken.sql'"
            ).fetchone()
            is None
        )


def test_local_identity_migration_preserves_existing_reviewer_and_ownership() -> None:
    database_url = settings().database_url
    schema = f"identity_test_{uuid.uuid4().hex}"
    isolated = make_conninfo(database_url, options=f"-c search_path={schema}")
    with psycopg.connect(database_url) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with TemporaryDirectory() as directory:
            shutil.copy("infra/migrations/001_local_foundation.sql", directory)
            migrate(isolated, Path(directory))
        with psycopg.connect(isolated) as connection:
            connection.execute(
                "UPDATE local_profile SET reviewer_name = 'Existing reviewer' WHERE id = 1"
            )
        migrate(isolated, Path("infra/migrations"))
        store = ProfileStore(isolated)
        before = store.load()
        assert before.user_id == LOCAL_USER_ID
        assert before.reviewer_name == "Existing reviewer"
        saved = store.save(ReviewerSetting(reviewer_name="  Updated reviewer  "))
        migrate(isolated, Path("infra/migrations"))
        assert store.load() == saved
        assert saved.user_id == before.user_id
        assert saved.reviewer_name == "Updated reviewer"
        with psycopg.connect(isolated) as connection:
            assert connection.execute("SELECT count(*) FROM users").fetchone() == (1,)
            project_id = uuid.uuid4()
            connection.execute(
                "INSERT INTO projects (id, owner_id) VALUES (%s, %s)", (project_id, LOCAL_USER_ID)
            )
            assert connection.execute(
                "SELECT owner_id FROM projects WHERE id = %s", (project_id,)
            ).fetchone() == (LOCAL_USER_ID,)
            with pytest.raises(psycopg.errors.ForeignKeyViolation), connection.transaction():
                connection.execute(
                    "INSERT INTO projects (id, owner_id) VALUES (%s, %s)",
                    (uuid.uuid4(), uuid.uuid4()),
                )
            with pytest.raises(psycopg.errors.NotNullViolation), connection.transaction():
                connection.execute("INSERT INTO projects (id) VALUES (%s)", (uuid.uuid4(),))
    finally:
        with psycopg.connect(database_url) as connection:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_profile_api_persists_name_and_refuses_foreign_write() -> None:
    store = ProfileStore(settings().database_url)
    before = store.load()
    try:
        request = Request(
            "http://127.0.0.1:8000/v1/profile",
            method="PUT",
            headers={"Content-Type": "application/json", "X-MenuMotion-Local-Request": "1"},
            data=b'{"reviewer_name":"Integration reviewer"}',
        )
        with urlopen(request, timeout=10) as response:
            assert response.status == 200
        assert store.load().reviewer_name == "Integration reviewer"
        request.add_header("Origin", "http://foreign.example")
        request.data = b'{"reviewer_name":"Attacker"}'
        with pytest.raises(HTTPError) as error:
            urlopen(request, timeout=10)
        assert error.value.code == 403
        assert store.load().reviewer_name == "Integration reviewer"
        assert store.load().user_id == before.user_id
    finally:
        store.save(ReviewerSetting(reviewer_name=before.reviewer_name))
