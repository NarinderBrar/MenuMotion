"""Owned project records, content-addressed private storage and retryable deletion."""

import hashlib
import io
import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from enum import StrEnum
from itertools import islice
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from minio import Minio
from minio.error import S3Error
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse
from urllib3.exceptions import HTTPError

from menumotion_api.config import Settings
from menumotion_api.profile import LOCAL_USER_ID, CurrentLocalProfile
from menumotion_api.storage import object_store

logger = logging.getLogger(__name__)


class ProjectStatus(StrEnum):
    CREATED = "created"
    INGESTING = "ingesting"
    NEEDS_INPUT = "needs_input"
    PLANNING = "planning"
    STORYBOARD_REVIEW = "storyboard_review"
    GENERATING = "generating"
    FINAL_REVIEW = "final_review"
    DELETING = "deleting"


def local_input_allowed(project: Any) -> bool:
    """True for synthetic fixtures and published papers, the inputs the local MVP may process."""
    get = project.get if isinstance(project, Mapping) else lambda key: getattr(project, key, False)
    return bool(get("is_fixture") or get("is_published"))


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: Annotated[str, Field(min_length=1, max_length=200)]


class Project(ProjectCreate):
    id: UUID
    owner_id: UUID
    status: ProjectStatus
    is_fixture: bool
    # Migration 026: set for every real paper (published or not, owner 2026-11-12).
    is_published: bool = False
    job_revision: int = 0
    event_sequence: int = Field(default=0, exclude=True)
    llm_cap_microusd: int = Field(default=3000000, exclude=True)
    # Task 3.6 revision limits (migration 024); internal, like the LLM cap.
    revision_count_limit: int = Field(default=40, exclude=True)  # Owner, 2026-11-20.
    revision_spend_limit_microusd: int = Field(default=1000000, exclude=True)
    upload_creation_key: str | None = Field(default=None, exclude=True)
    # Migration 030: the public address /r/<slug>, set on first publish.
    slug: str | None = Field(default=None, exclude=True)
    created_at: datetime
    updated_at: datetime


class Artifact(BaseModel):
    id: UUID
    project_id: UUID
    sha256: str
    object_key: str
    mime: str
    size_bytes: int
    kind: Literal["original", "derived"]
    classification: Literal["private", "public"]
    producer: str
    tool_versions: dict[str, str]
    created_at: datetime


class ProjectError(Exception):
    status_code = 503


class ProjectNotFound(ProjectError):
    status_code = 404


class ProjectConflict(ProjectError):
    status_code = 409


class ProjectStore:
    def __init__(self, settings: Settings, store: Minio | None = None) -> None:
        self.settings = settings
        self.store = store if store is not None else object_store(settings)

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[dict[str, object]]]:
        try:
            with psycopg.connect(
                self.settings.database_url, connect_timeout=3, row_factory=dict_row
            ) as connection:
                yield connection
        except psycopg.IntegrityError as exc:
            raise ProjectConflict("The change violates a project data constraint") from exc
        except (psycopg.Error, S3Error, HTTPError, OSError) as exc:
            logger.exception("Project database/storage operation failed")
            raise ProjectError("Project storage is unavailable; retry the request") from exc

    @staticmethod
    def lock_project(
        connection: psycopg.Connection[dict[str, object]], project_id: UUID, owner_id: UUID
    ) -> Project:
        row = connection.execute(
            "SELECT * FROM projects WHERE id = %s AND owner_id = %s FOR UPDATE",
            (project_id, owner_id),
        ).fetchone()
        if row is None:
            raise ProjectNotFound("Project not found")
        return Project.model_validate(row)

    def create(
        self, title: str, owner_id: UUID = LOCAL_USER_ID, *, is_fixture: bool = False
    ) -> Project:
        title = ProjectCreate(title=title).title
        with self.connection() as connection:
            row = connection.execute(
                "INSERT INTO projects (id, owner_id, title, is_fixture) "
                "VALUES (%s, %s, %s, %s) RETURNING *",
                (uuid4(), owner_id, title, is_fixture),
            ).fetchone()
            return Project.model_validate(row)

    def list_projects(self, owner_id: UUID, limit: int, offset: int) -> list[Project]:
        with self.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM projects WHERE owner_id = %s "
                "ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
                (owner_id, limit, offset),
            ).fetchall()
            return [Project.model_validate(row) for row in rows]

    def get(self, project_id: UUID, owner_id: UUID = LOCAL_USER_ID) -> Project:
        with self.connection() as connection:
            row = connection.execute(
                "SELECT * FROM projects WHERE id = %s AND owner_id = %s", (project_id, owner_id)
            ).fetchone()
            if row is None:
                raise ProjectNotFound("Project not found")
            return Project.model_validate(row)

    def transition(
        self, project_id: UUID, status: ProjectStatus, owner_id: UUID = LOCAL_USER_ID
    ) -> Project:
        """Trusted workflow primitive; deliberately not an HTTP endpoint."""
        with self.connection() as connection:
            self.lock_project(connection, project_id, owner_id)
            row = connection.execute(
                "UPDATE projects SET status = %s WHERE id = %s RETURNING *",
                (status.value, project_id),
            ).fetchone()
            return Project.model_validate(row)

    def put_artifact(
        self,
        project_id: UUID,
        content: bytes,
        *,
        mime: str,
        kind: Literal["original", "derived"],
        producer: str,
        classification: Literal["private", "public"] = "private",
        owner_id: UUID = LOCAL_USER_ID,
        tool_versions: dict[str, str] | None = None,
        parents: tuple[UUID, ...] = (),
    ) -> Artifact:
        """Trusted producer path, not an unvalidated public upload endpoint."""
        digest = hashlib.sha256(content).hexdigest()
        versions = dict(tool_versions or {})
        parent_ids = set(parents)
        key = f"projects/{project_id}/objects/{digest}"
        with self.connection() as connection:
            project = self.lock_project(connection, project_id, owner_id)
            if project.status == ProjectStatus.DELETING:
                raise ProjectConflict("Project is being deleted")
            existing = connection.execute(
                "SELECT * FROM artifacts WHERE project_id = %s AND sha256 = %s",
                (project_id, f"sha256:{digest}"),
            ).fetchone()
            if existing is not None:
                artifact = Artifact.model_validate(existing)
                if (artifact.kind, artifact.classification, artifact.mime, artifact.producer) != (
                    kind,
                    classification,
                    mime,
                    producer,
                ):
                    raise ProjectConflict(
                        "Existing content has different provenance or classification"
                    )
                recorded_parents = {
                    row["parent_id"]
                    for row in connection.execute(
                        "SELECT parent_id FROM artifact_parents WHERE project_id = %s AND "
                        "artifact_id = %s",
                        (project_id, artifact.id),
                    ).fetchall()
                }
                if artifact.tool_versions != versions or recorded_parents != parent_ids:
                    raise ProjectConflict(
                        "Existing content has different version or parent provenance"
                    )
            else:
                row = connection.execute(
                    "INSERT INTO artifacts (id, project_id, sha256, object_key, mime, size_bytes, "
                    "kind, classification, producer, tool_versions) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                    (
                        uuid4(),
                        project_id,
                        f"sha256:{digest}",
                        key,
                        mime,
                        len(content),
                        kind,
                        classification,
                        producer,
                        Jsonb(versions),
                    ),
                ).fetchone()
                artifact = Artifact.model_validate(row)
                for parent in sorted(parent_ids):
                    connection.execute(
                        "INSERT INTO artifact_parents (project_id, artifact_id, parent_id) "
                        "VALUES (%s, %s, %s)",
                        (project_id, artifact.id, parent),
                    )
            # Holding the project lock prevents deletion from racing this trusted write.
            self.store.put_object(
                self.settings.s3_bucket, key, io.BytesIO(content), len(content), content_type=mime
            )
            return artifact

    def artifacts(self, project_id: UUID, owner_id: UUID) -> list[Artifact]:
        with self.connection() as connection:
            self.lock_project(connection, project_id, owner_id)
            return [
                Artifact.model_validate(row)
                for row in connection.execute(
                    "SELECT * FROM artifacts WHERE project_id = %s ORDER BY created_at, id",
                    (project_id,),
                ).fetchall()
            ]

    def delete(self, project_id: UUID, owner_id: UUID = LOCAL_USER_ID) -> None:
        # Commit intent before touching S3. A crash/failure must leave the project retryable.
        with self.connection() as connection:
            row = connection.execute(
                "SELECT owner_id FROM projects WHERE id = %s FOR UPDATE", (project_id,)
            ).fetchone()
            if row is None:
                return
            if row["owner_id"] != owner_id:
                raise ProjectNotFound("Project not found")
            if connection.execute(
                "SELECT 1 FROM publication_releases "
                "WHERE project_id = %s AND status = 'live' LIMIT 1",
                (project_id,),
            ).fetchone():
                raise ProjectConflict("Unpublish live releases before deleting the project")
            if connection.execute(
                "SELECT 1 FROM llm_requests WHERE project_id=%s AND status='running' LIMIT 1",
                (project_id,),
            ).fetchone():
                raise ProjectConflict(
                    "Wait for gateway requests or recover their expired reservations"
                )
            if connection.execute(
                "SELECT 1 FROM uploads WHERE project_id=%s "
                "AND transfer_until>clock_timestamp() LIMIT 1",
                (project_id,),
            ).fetchone():
                raise ProjectConflict("Wait for issued upload URLs and transfers to expire")
            if connection.execute(
                "SELECT 1 FROM jobs WHERE project_id = %s AND transfer_until > clock_timestamp() "
                "LIMIT 1",
                (project_id,),
            ).fetchone():
                raise ProjectConflict("Wait for issued transfer URLs and local transfers to expire")
            if connection.execute(
                "SELECT 1 FROM jobs WHERE project_id = %s AND status IN ('queued', 'leased') "
                "UNION ALL SELECT 1 FROM uploads WHERE project_id = %s AND status = 'pending' "
                "UNION ALL SELECT 1 FROM generation_runs "
                "WHERE project_id = %s AND status = 'running' LIMIT 1",
                (project_id, project_id, project_id),
            ).fetchone():
                raise ProjectConflict("Stop active jobs and transfers before deleting the project")
            connection.execute(
                "UPDATE projects SET status = 'deleting' WHERE id = %s", (project_id,)
            )

        with self.connection() as connection:
            row = connection.execute(
                "SELECT id FROM projects WHERE id = %s AND owner_id = %s FOR UPDATE",
                (project_id, owner_id),
            ).fetchone()
            if row is None:
                return
            prefix = f"projects/{project_id}/"
            objects = list(
                islice(
                    self.store.list_objects(self.settings.s3_bucket, prefix=prefix, recursive=True),
                    1000,
                )
            )
            for obj in objects:
                if obj.object_name is None or not obj.object_name.startswith(prefix):
                    raise ProjectError("Storage returned an unexpected object namespace")
                self.store.remove_object(self.settings.s3_bucket, obj.object_name)
            if (
                next(
                    self.store.list_objects(self.settings.s3_bucket, prefix=prefix, recursive=True),
                    None,
                )
                is not None
            ):
                raise ProjectError("Project cleanup is incomplete; retry deletion")
            connection.execute("DELETE FROM projects WHERE id = %s", (project_id,))


def project_store() -> ProjectStore:
    try:
        return ProjectStore(Settings.from_env())
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Project storage is unavailable") from exc


ProjectStoreDep = Annotated[ProjectStore, Depends(project_store)]
router = APIRouter(prefix="/v1/projects", tags=["Projects"])


@router.post("", status_code=201)
def create_project(
    body: ProjectCreate, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> Project:
    return store.create(body.title, profile.user_id)


@router.get("")
def list_projects(
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Project]:
    return store.list_projects(profile.user_id, limit, offset)


@router.get("/{project_id}")
def get_project(project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep) -> Project:
    return store.get(project_id, profile.user_id)


@router.get("/{project_id}/artifacts")
def list_artifacts(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> list[Artifact]:
    return store.artifacts(project_id, profile.user_id)


@router.delete("/{project_id}", status_code=204)
def delete_project(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> Response:
    store.delete(project_id, profile.user_id)
    return Response(status_code=204)


def install_project_api(app: FastAPI) -> None:
    app.include_router(router)

    @app.exception_handler(ProjectError)
    def project_error(_request: Request, exc: ProjectError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})
