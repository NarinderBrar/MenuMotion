"""Isolated synthetic database/object fixtures for opt-in integration checks."""

import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from menumotion_api.bootstrap import migrate
from menumotion_api.config import Settings
from menumotion_api.projects import ProjectStore
from psycopg import sql
from psycopg.conninfo import make_conninfo


@pytest.fixture
def core() -> Iterator[ProjectStore]:
    if os.environ.get("MENUMOTION_INTEGRATION") != "1":
        pytest.skip("Run make integration")
    settings = Settings(
        database_url="postgresql://menumotion:local-development-only@127.0.0.1:5432/menumotion",
        s3_endpoint="127.0.0.1:9000",
        s3_access_key="menumotion-local",
        s3_secret_key="local-development-only",
        s3_bucket="menumotion-private",
    )
    schema = f"core_test_{uuid4().hex}"
    with psycopg.connect(settings.database_url) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    isolated = replace(
        settings,
        database_url=make_conninfo(settings.database_url, options=f"-c search_path={schema}"),
    )
    service = ProjectStore(isolated)
    try:
        migrate(isolated.database_url, Path("infra/migrations"))
        yield service
    finally:
        try:
            with psycopg.connect(isolated.database_url) as connection:
                if connection.execute("SELECT to_regclass('projects')").fetchone() != (None,):
                    for (project_id,) in connection.execute("SELECT id FROM projects"):
                        prefix = f"projects/{project_id}/"
                        for obj in service.store.list_objects(
                            settings.s3_bucket, prefix=prefix, recursive=True
                        ):
                            assert obj.object_name is not None and obj.object_name.startswith(
                                prefix
                            )
                            service.store.remove_object(settings.s3_bucket, obj.object_name)
        finally:
            with psycopg.connect(settings.database_url) as connection:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
