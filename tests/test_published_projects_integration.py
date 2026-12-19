"""Published-paper projects (migration 026): created explicitly, never mixed with
synthetic fixtures, immutable, and the only real input the local MVP accepts."""

import os

import psycopg
import pytest
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectConflict, ProjectStore
from menumotion_api.uploads import create_fixture, fixture_project

pytestmark = pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1", reason="Run make integration"
)


def test_published_project_is_created_and_accepted_for_upload(core: ProjectStore) -> None:
    project = create_fixture(
        core, LOCAL_USER_ID, "Published paper", "published-key-1", published=True
    )
    assert project.is_published and not project.is_fixture
    with core.connection() as conn:
        assert fixture_project(core, project.id, LOCAL_USER_ID, conn).id == project.id
    # The same key with a different input class is a different request.
    with pytest.raises(ProjectConflict):
        create_fixture(core, LOCAL_USER_ID, "Published paper", "published-key-1")


def test_unclassified_projects_stay_refused(core: ProjectStore) -> None:
    plain = core.create("Unpublished manuscript")
    assert not plain.is_fixture and not plain.is_published
    with core.connection() as conn, pytest.raises(ProjectConflict):
        fixture_project(core, plain.id, LOCAL_USER_ID, conn)


def test_input_class_is_exclusive_and_immutable(core: ProjectStore) -> None:
    synthetic = create_fixture(core, LOCAL_USER_ID, "Synthetic", "synthetic-key-1")
    published = create_fixture(core, LOCAL_USER_ID, "Published", "published-key-2", published=True)
    with psycopg.connect(core.settings.database_url) as conn:
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute("UPDATE projects SET is_published=true WHERE id=%s", (synthetic.id,))
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute("UPDATE projects SET is_published=false WHERE id=%s", (published.id,))
