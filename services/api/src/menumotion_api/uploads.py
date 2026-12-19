"""Private, retryable uploads for synthetic fixtures; parsing is deliberately separate."""

import hashlib
import re
import tempfile
import unicodedata
from datetime import datetime, timedelta
from pathlib import PurePath
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException
from minio import Minio
from minio.error import S3Error
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from menumotion_api.planner.contracts import MAX_VIDEO_SECONDS, MIN_VIDEO_SECONDS
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import (
    Project,
    ProjectConflict,
    ProjectCreate,
    ProjectNotFound,
    ProjectStore,
    ProjectStoreDep,
    local_input_allowed,
)

MAX_UPLOAD = 250 * 1024 * 1024
EXTENSIONS = {".zip", ".pdf", ".md", ".txt", ".csv", ".png", ".jpg", ".jpeg", ".wav", ".py"}


class ResearchVideoPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audience: Literal["researchers", "students", "general", "industry"] = "researchers"
    technical_detail: Literal["accessible", "balanced", "technical"] = "balanced"
    narration: Literal["ai", "uploaded", "silent"] = "ai"
    sections: list[
        Literal[
            "Introduction",
            "Research gap",
            "Objectives",
            "Methodology",
            "Results",
            "Discussion",
            "Limitations",
            "Conclusion",
            "Future work",
            "References",
        ]
    ] = Field(min_length=1, max_length=10)
    # Chosen on the Preferences step (owner, 2026-11-20): the AI voice, and the look
    # that picks the project's palette family (planner/palettes.py).
    voice: str = "af_heart"
    look: Literal["surprise", "light", "dark", "paper"] = "surprise"
    colour_mood: Literal["any", "warm", "cool", "muted", "vivid"] = "any"

    @field_validator("voice")
    @classmethod
    def listed_voice(cls, value: str) -> str:
        from menumotion_api.voice_options import VOICES

        if value not in VOICES:
            raise ValueError("Choose one of the listed voices")
        return value


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    production_style: Literal["basic", "detailed"] = Field(
        default="basic", exclude_if=lambda v: v == "basic"
    )
    audience: Literal["general", "specialist"] = "general"
    duration_seconds: Annotated[
        int, Field(ge=int(MIN_VIDEO_SECONDS), le=int(MAX_VIDEO_SECONDS), strict=True)
    ] = 120
    include_lab: bool = True
    # Outputs are chosen with the other preferences (owner, 2026-11-20).
    include_video: bool = True
    include_page: bool = True
    awaiting_video_preferences: bool = False
    research_video: ResearchVideoPreferences | None = None

    @model_validator(mode="after")
    def video_duration_step(self) -> "Preferences":
        if self.research_video is not None and self.duration_seconds % 15:
            raise ValueError("Research video duration must use 15-second increments")
        return self


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: Annotated[str, Field(min_length=1, max_length=200)]
    sha256: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    size_bytes: Annotated[int, Field(ge=1, le=MAX_UPLOAD, strict=True)]
    preferences: Preferences = Field(default_factory=Preferences)

    @field_validator("filename")
    @classmethod
    def safe_name(cls, value: str) -> str:
        if (
            value != value.strip()
            or "/" in value
            or "\\" in value
            or any(unicodedata.category(char).startswith("C") for char in value)
            or PurePath(value).suffix.lower() not in EXTENSIONS
        ):
            raise ValueError("Use a plain filename with a supported extension")
        return value

    @model_validator(mode="after")
    def csv_cap(self) -> "UploadRequest":
        if PurePath(self.filename).suffix.lower() == ".csv" and self.size_bytes > 50 * 1024 * 1024:
            raise ValueError("CSV files are limited to 50 MiB")
        return self


class Upload(BaseModel):
    id: UUID
    project_id: UUID
    filename: str
    status: Literal["pending", "complete", "failed"]
    declared_sha256: str
    declared_size: int
    preferences: Preferences
    sha256: str | None
    size_bytes: int | None
    artifact_id: UUID | None
    created_at: datetime


class UploadTicket(BaseModel):
    upload: Upload
    upload_url: str | None = None
    expires_in: int = 0


def request_key(values: list[str] | None) -> str:
    if (
        values is None
        or len(values) != 1
        or re.fullmatch(r"[A-Za-z0-9_-]{8,128}", values[0]) is None
    ):
        raise HTTPException(
            400, "One Idempotency-Key of 8–128 letters, digits, underscores or hyphens is required"
        )
    return values[0]


def fixture_project(store: ProjectStore, project_id: UUID, owner_id: UUID, conn: Any) -> Project:
    project = store.lock_project(conn, project_id, owner_id)
    if not local_input_allowed(project) or project.status == "deleting":
        raise ProjectConflict(
            "Uploads currently accept only active synthetic or published-paper projects"
        )
    return project


class UploadProjectCreate(ProjectCreate):
    # "published" (migration 026) now means any real paper, published or not: the
    # local MVP accepts unpublished work (owner, 2026-11-12). "synthetic" is for tests.
    source: Literal["synthetic", "published"] = "synthetic"


def create_fixture(
    store: ProjectStore, owner_id: UUID, title: str, key: str, *, published: bool = False
) -> Project:
    with store.connection() as conn:
        # Serialize creation/idempotency for the fixed local owner.
        conn.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (owner_id,))
        existing = conn.execute(
            "SELECT * FROM projects WHERE owner_id=%s AND upload_creation_key=%s", (owner_id, key)
        ).fetchone()
        if existing is not None:
            if (
                existing["title"] != title
                or existing["is_published"] != published
                or existing["status"] == "deleting"
            ):
                raise ProjectConflict("Project creation key was used for a different request")
            return Project.model_validate(existing)
        row = conn.execute(
            "INSERT INTO projects (id,owner_id,title,is_fixture,is_published,upload_creation_key) "
            "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
            (uuid4(), owner_id, title, not published, published, key),
        ).fetchone()
        return Project.model_validate(row)


def issue_upload(
    store: ProjectStore, project_id: UUID, owner_id: UUID, body: UploadRequest, key: str
) -> UploadTicket:
    with store.connection() as conn:
        fixture_project(store, project_id, owner_id, conn)
        row = conn.execute(
            "SELECT * FROM uploads WHERE project_id=%s AND idempotency_key=%s", (project_id, key)
        ).fetchone()
        if row is not None:
            if (
                row["filename"],
                row["declared_sha256"],
                row["declared_size"],
                Preferences.model_validate(row["preferences"]).model_dump(),
            ) != (body.filename, body.sha256, body.size_bytes, body.preferences.model_dump()):
                raise ProjectConflict("Upload key was used for different files or preferences")
            if row["status"] == "failed":
                raise ProjectConflict("Upload was cancelled; start a new upload")
        else:
            count = conn.execute(
                "SELECT count(*) AS count FROM uploads WHERE project_id=%s", (project_id,)
            ).fetchone()
            assert count is not None
            if int(str(count["count"])) >= 200:
                raise ProjectConflict("A project is limited to 200 upload records")
            upload_id = uuid4()
            object_key = f"projects/{project_id}/uploads/{upload_id}/payload"
            row = conn.execute(
                "INSERT INTO uploads (id,project_id,object_key,filename,idempotency_key,"
                "declared_sha256,declared_size,preferences) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                (
                    upload_id,
                    project_id,
                    object_key,
                    body.filename,
                    key,
                    body.sha256,
                    body.size_bytes,
                    Jsonb(body.preferences.model_dump()),
                ),
            ).fetchone()
        assert row is not None
        upload = Upload.model_validate(row)
        if upload.status == "complete":
            return UploadTicket(upload=upload)
        conn.execute(
            "UPDATE uploads SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
            (upload.id,),
        )
        signer = Minio(
            "127.0.0.1:9000",
            access_key=store.settings.s3_access_key,
            secret_key=store.settings.s3_secret_key,
            secure=False,
            region="us-east-1",
        )
        url = signer.presigned_put_object(
            store.settings.s3_bucket, str(row["object_key"]), expires=timedelta(seconds=15)
        )
        return UploadTicket(upload=upload, upload_url=url, expires_in=15)


def locked_upload(
    store: ProjectStore, upload_id: UUID, owner_id: UUID, conn: Any
) -> dict[str, Any]:
    row = conn.execute("SELECT project_id FROM uploads WHERE id=%s", (upload_id,)).fetchone()
    if row is None:
        raise ProjectNotFound("Upload not found")
    fixture_project(store, row["project_id"], owner_id, conn)
    result = conn.execute("SELECT * FROM uploads WHERE id=%s FOR UPDATE", (upload_id,)).fetchone()
    if result is None:
        raise ProjectNotFound("Upload not found")
    return dict(result)


def complete_upload(store: ProjectStore, upload_id: UUID, owner_id: UUID) -> Upload:
    with store.connection() as conn:
        row = locked_upload(store, upload_id, owner_id, conn)
        if row["status"] == "complete":
            return Upload.model_validate(row)
        if row["status"] != "pending":
            raise ProjectConflict("Upload was cancelled")
        try:
            metadata = store.store.stat_object(store.settings.s3_bucket, row["object_key"])
        except S3Error as exc:
            if exc.code in {"NoSuchKey", "NoSuchObject"}:
                raise ProjectConflict("Upload is incomplete; retry sending the file") from exc
            raise
        if metadata.size != row["declared_size"]:
            raise ProjectConflict("Uploaded size differs from the declared size; retry the file")
        response = store.store.get_object(store.settings.s3_bucket, row["object_key"])
        digest, size = hashlib.sha256(), 0
        with tempfile.TemporaryFile() as content:
            try:
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > row["declared_size"]:
                        raise ProjectConflict("Uploaded size changed; retry the file")
                    digest.update(chunk)
                    content.write(chunk)
            finally:
                response.close()
                response.release_conn()
            sha = "sha256:" + digest.hexdigest()
            if size != row["declared_size"] or sha != row["declared_sha256"]:
                raise ProjectConflict("Uploaded checksum or size differs; retry the file")
            project_id = row["project_id"]
            final_key = f"projects/{project_id}/objects/{digest.hexdigest()}"
            artifact = conn.execute(
                "SELECT * FROM artifacts WHERE project_id=%s AND sha256=%s", (project_id, sha)
            ).fetchone()
            if artifact is not None and (
                artifact["kind"],
                artifact["classification"],
                artifact["producer"],
            ) != ("original", "private", "upload-v1"):
                raise ProjectConflict("Existing bytes have different provenance")
            artifact_id = artifact["id"] if artifact is not None else uuid4()
            content.seek(0)
            store.store.put_object(
                store.settings.s3_bucket,
                final_key,
                content,
                size,
                content_type="application/octet-stream",
            )
            if artifact is None:
                conn.execute(
                    "INSERT INTO artifacts (id,project_id,sha256,object_key,mime,size_bytes,"
                    "kind,classification,producer) "
                    "VALUES (%s,%s,%s,%s,'application/octet-stream',%s,"
                    "'original','private','upload-v1')",
                    (artifact_id, project_id, sha, final_key, size),
                )
            verified = conn.execute(
                "UPDATE uploads SET status='complete',sha256=%s,size_bytes=%s,artifact_id=%s "
                "WHERE id=%s RETURNING *",
                (sha, size, artifact_id, upload_id),
            ).fetchone()
            return Upload.model_validate(verified)


router = APIRouter(tags=["Synthetic uploads"])
Key = Annotated[list[str] | None, Header(alias="Idempotency-Key")]


@router.post("/v1/synthetic-projects", status_code=201)
def synthetic_project(
    body: UploadProjectCreate,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    idempotency_key: Key = None,
) -> Project:
    return create_fixture(
        store,
        profile.user_id,
        body.title,
        request_key(idempotency_key),
        published=body.source == "published",
    )


@router.post("/v1/projects/{project_id}/uploads")
def start_upload(
    project_id: UUID,
    body: UploadRequest,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    idempotency_key: Key = None,
) -> UploadTicket:
    return issue_upload(store, project_id, profile.user_id, body, request_key(idempotency_key))


@router.get("/v1/projects/{project_id}/uploads")
def list_uploads(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> list[Upload]:
    with store.connection() as conn:
        fixture_project(store, project_id, profile.user_id, conn)
        return [
            Upload.model_validate(row)
            for row in conn.execute(
                "SELECT * FROM uploads WHERE project_id=%s ORDER BY created_at,id", (project_id,)
            ).fetchall()
        ]


@router.post("/v1/uploads/{upload_id}/complete")
def upload_complete(
    upload_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> Upload:
    return complete_upload(store, upload_id, profile.user_id)


@router.post("/v1/uploads/{upload_id}/cancel")
def cancel_upload(upload_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep) -> Upload:
    with store.connection() as conn:
        row = locked_upload(store, upload_id, profile.user_id, conn)
        if row["status"] == "complete":
            raise ProjectConflict("Verified uploads cannot be cancelled")
        result = conn.execute(
            "UPDATE uploads SET status='failed' WHERE id=%s RETURNING *", (upload_id,)
        ).fetchone()
        return Upload.model_validate(result)


@router.post("/v1/uploads/{upload_id}/retry")
def retry_upload(
    upload_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> UploadTicket:
    with store.connection() as conn:
        row = conn.execute("SELECT * FROM uploads WHERE id=%s", (upload_id,)).fetchone()
        if row is None:
            raise ProjectNotFound("Upload not found")
        fixture_project(store, UUID(str(row["project_id"])), profile.user_id, conn)
        if not row["idempotency_key"] or row["declared_sha256"] is None:
            raise ProjectConflict("This legacy upload has no retry metadata")
        body = UploadRequest(
            filename=str(row["filename"]),
            sha256=str(row["declared_sha256"]),
            size_bytes=int(str(row["declared_size"])),
            preferences=Preferences.model_validate(row["preferences"]),
        )
        project_id, key = UUID(str(row["project_id"])), str(row["idempotency_key"])
    return issue_upload(store, project_id, profile.user_id, body, key)
