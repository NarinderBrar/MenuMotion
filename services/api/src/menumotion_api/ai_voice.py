"""AI voice: Kokoro speaks the storyboard narration (owner decision 2026-11-12).

The author asks for a voice; a CPU job runs the Kokoro sandbox (infra/tts) and returns
one WAV covering the whole timeline, each scene's speech starting at that scene's start.
The author listens and may use it at Approve. The video then carries an AI voice note.
"""

import base64
import binascii
import io
import json
import wave
from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Header
from fastapi.responses import Response
from menumotion_pipeline.queue import JobConflict, Queue
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from menumotion_api.audio_response import audio_response
from menumotion_api.jobs import QueueDep, Token
from menumotion_api.profile import CurrentLocalProfile
from menumotion_api.projects import ProjectConflict, ProjectNotFound, ProjectStore, ProjectStoreDep
from menumotion_api.revision_rules import checked_document, sealed_document
from menumotion_api.revisions import draft, revision, save_draft
from menumotion_api.voice_options import VOICES
from menumotion_api.voice_timeline import (
    MAX_SCENE_S,
    draft_timeline,
    natural_layout,
    natural_lines,
    retimed,
)
from menumotion_specs.canonical import content_hash

router = APIRouter(tags=["AI voice"])
MAX_ENVELOPE = 96 * 1024 * 1024
MAX_WAV = 64 * 1024 * 1024
RATE = 24000
PRODUCER = "kokoro-v1"


class VoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    voice: Annotated[str, Field(pattern=r"^[a-z]{2}_[a-z]{2,20}$")] = "af_heart"


def narration_lines(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "scene_id": scene["id"],
            "start": float(scene["narration"]["start"]),
            "end": float(scene["narration"]["end"]),
            "text": scene["narration"]["text"],
        }
        for scene in document["storyboard"]["scenes"]
        if scene["narration"]["text"].strip()
    ]


@router.get("/v1/ai-voices")
def voices() -> dict[str, Any]:
    return {"voices": [{"id": key, "label": label} for key, label in VOICES.items()]}


def enqueue_voice(
    conn: Any,
    queue: Queue,
    project_id: UUID,
    number: int,
    document: dict[str, Any],
    voice: str,
    *,
    natural: bool = False,
) -> None:
    """Queue a voice job. New natural jobs preserve planned holds at normal speech speed.

    Natural jobs carry relative planned holds, so a draft retimed by its own voice reuses
    the finished job instead of synthesizing again.
    """
    if not narration_lines(document):
        raise ProjectConflict("The storyboard has no narration to speak")
    spec: dict[str, Any] = (
        {
            "voice": voice,
            "layout": "natural",
            "timing_policy": "planned-holds-v1",
            "lines": natural_lines(document),
        }
        if natural
        else {"voice": voice, "lines": narration_lines(document)}
    )
    job = conn.execute(
        "SELECT * FROM jobs WHERE project_id=%s AND kind='ai_voice' AND spec=%s "
        "ORDER BY created_at DESC LIMIT 1",
        (project_id, Jsonb(spec)),
    ).fetchone()
    if job is None or job["status"] in {"failed", "cancelled", "expired"}:
        key = "ai-voice-" + content_hash(spec)[7:39]
        if job is not None:
            key += "-" + uuid4().hex[:8]
        job = queue.enqueue(
            conn,
            project_id,
            key=key,
            kind="ai_voice",
            pool="cpu",
            timeout_seconds=900,
            spec=spec,
        )
    existing = conn.execute(
        "SELECT id FROM ai_voices WHERE project_id=%s AND job_id=%s",
        (project_id, job["id"]),
    ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO ai_voices (id,project_id,revision,job_id,voice) VALUES (%s,%s,%s,%s,%s)",
            (uuid4(), project_id, number, job["id"], voice),
        )
    else:
        conn.execute(
            "UPDATE ai_voices SET created_at=clock_timestamp() WHERE project_id=%s AND id=%s",
            (project_id, existing["id"]),
        )


def spoken(document: dict[str, Any]) -> list[tuple[str, str]]:
    """What the voice says, scene by scene, without timing."""
    return [
        (scene["id"], " ".join(scene["narration"]["text"].split()))
        for scene in document["storyboard"]["scenes"]
    ]


def auto_voice(
    conn: Any,
    project_id: UUID,
    number: int,
    before: dict[str, Any] | None,
    after: dict[str, Any],
) -> None:
    """Remake the AI voice when a saved edit changed the spoken narration (owner,
    2026-11-20), so Render never stops on an outdated voice. Timing-only changes (the
    voice's own retiming) leave the voice alone. Best effort: never blocks the save."""
    from menumotion_api.config import Settings
    from menumotion_api.production_narration import frozen_narration

    try:
        if before is not None and spoken(before) == spoken(after):
            return
        status = conn.execute("SELECT status FROM projects WHERE id=%s", (project_id,)).fetchone()
        if status is None or status["status"] != "storyboard_review":
            return
        frozen = frozen_narration(conn, project_id)
        preference = ((frozen or {}).get("document") or {}).get("report", {}).get("narration")
        if not preference or preference.get("mode") != "ai":
            return
        if not narration_lines(after):
            return
        enqueue_voice(
            conn,
            Queue(Settings.from_env().database_url),
            project_id,
            number,
            after,
            preference.get("voice", "af_heart"),
            natural=True,
        )
    except (ProjectConflict, JobConflict, KeyError, ValueError):
        return


@router.post("/v1/projects/{project_id}/ai-voice")
def request_voice(
    project_id: UUID,
    body: VoiceRequest,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    queue: QueueDep,
) -> dict[str, Any]:
    if body.voice not in VOICES:
        raise ProjectConflict("Choose one of the listed voices")
    with store.connection() as conn:
        project = store.lock_project(conn, project_id, profile.user_id)
        if project.status not in {"storyboard_review", "final_review"}:
            raise ProjectConflict("An AI voice needs a planned storyboard")
        head = revision(conn, project_id)
        current = draft(conn, project_id, head)
        if current["stale"]:
            raise ProjectConflict("Reload the current storyboard before making its voice")
        enqueue_voice(
            conn,
            queue,
            project_id,
            head["revision"],
            current["document"],
            body.voice,
            # A frozen final-review draft cannot be retimed; keep fit-to-slot there.
            natural=project.status == "storyboard_review",
        )
        return latest(conn, project_id)


def latest(conn: Any, project_id: UUID) -> dict[str, Any]:
    row = conn.execute(
        "SELECT v.*, j.status AS job_status,j.spec AS job_spec FROM ai_voices v JOIN jobs j "
        "ON j.project_id=v.project_id AND j.id=v.job_id "
        "WHERE v.project_id=%s ORDER BY v.created_at DESC LIMIT 1",
        (project_id,),
    ).fetchone()
    if row is None:
        return {"voice": None}
    report = row["report"] or {}
    current = draft(conn, project_id, revision(conn, project_id))
    return {
        "voice": {
            "id": str(row["id"]),
            "voice": row["voice"],
            "label": VOICES.get(row["voice"], row["voice"]),
            "revision": row["revision"],
            "status": row["job_status"],
            "artifact_id": str(row["artifact_id"]) if row["artifact_id"] else None,
            "audio_url": f"/v1/projects/{project_id}/ai-voice/{row['id']}/audio"
            if row["artifact_id"]
            else None,
            "duration_s": report.get("duration_s"),
            "warnings": report.get("warnings", []),
            "matches_draft": voice_matches(row["job_spec"], row["report"], current["document"]),
        }
    }


@router.get("/v1/projects/{project_id}/ai-voice")
def read_voice(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        return latest(conn, project_id)


@router.get("/v1/projects/{project_id}/storyboard-narration")
def storyboard_narration(
    project_id: UUID, profile: CurrentLocalProfile, store: ProjectStoreDep
) -> dict[str, Any]:
    from menumotion_api.production_narration import frozen_narration, uploaded_recording

    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        current = draft(conn, project_id, revision(conn, project_id))
        frozen = frozen_narration(conn, project_id)
        report = (frozen or {}).get("document", {}).get("report", {})
        preference = report.get("narration") or {
            "mode": "uploaded" if report.get("voiceover") else "silent",
            "voice": "af_heart",
        }
        uploaded, warning = None, None
        try:
            artifact = uploaded_recording(conn, project_id)
            if artifact:
                uploaded = {
                    "artifact_id": str(artifact),
                    "audio_url": f"/v1/projects/{project_id}/storyboard-narration/audio",
                }
        except JobConflict as error:
            warning = str(error)
        return {
            "preference": preference,
            "draft_version": current["version"],
            "ai_voice": latest(conn, project_id)["voice"],
            "uploaded": uploaded,
            "warning": warning,
        }


@router.get("/v1/projects/{project_id}/storyboard-narration/audio")
def uploaded_audio(
    project_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    from menumotion_api.production_narration import uploaded_recording

    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        artifact = uploaded_recording(conn, project_id)
        row = (
            conn.execute(
                "SELECT object_key FROM artifacts WHERE project_id=%s AND id=%s "
                "AND classification='private'",
                (project_id, artifact),
            ).fetchone()
            if artifact
            else None
        )
    if row is None:
        raise ProjectNotFound("Uploaded narration is unavailable")
    return audio_response(read(store, str(row["object_key"]), MAX_WAV), range_header)


@router.get("/v1/projects/{project_id}/ai-voice/{voice_id}/audio")
def voice_audio(
    project_id: UUID,
    voice_id: UUID,
    profile: CurrentLocalProfile,
    store: ProjectStoreDep,
    range_header: Annotated[str | None, Header(alias="Range")] = None,
) -> Response:
    with store.connection() as conn:
        store.lock_project(conn, project_id, profile.user_id)
        row = conn.execute(
            "SELECT a.object_key,a.size_bytes FROM ai_voices v JOIN artifacts a "
            "ON a.project_id=v.project_id AND a.id=v.artifact_id "
            "WHERE v.project_id=%s AND v.id=%s AND a.classification='private'",
            (project_id, voice_id),
        ).fetchone()
    if row is None:
        raise ProjectNotFound("AI voice not found")
    raw = read(store, str(row["object_key"]), MAX_WAV)
    return audio_response(raw, range_header)


def read(store: ProjectStore, key: str, limit: int) -> bytes:
    response = store.store.get_object(store.settings.s3_bucket, key)
    try:
        raw = response.read(limit + 1)
    finally:
        response.close()
        response.release_conn()
    if len(raw) > limit:
        raise JobConflict("AI voice object exceeds its limit")
    return raw


def check_wav(raw: bytes, expected_seconds: float) -> float:
    try:
        with wave.open(io.BytesIO(raw)) as audio:
            shape = (audio.getnchannels(), audio.getsampwidth(), audio.getframerate())
            seconds = float(audio.getnframes()) / float(audio.getframerate())
    except (wave.Error, EOFError) as error:
        raise JobConflict("AI voice is not a valid WAV") from error
    if shape != (1, 2, RATE) or abs(seconds - expected_seconds) > 0.05:
        raise JobConflict("AI voice WAV shape or length differs from the request")
    return seconds


def voice_matches(
    spec: dict[str, Any], report: dict[str, Any] | None, document: dict[str, Any]
) -> bool:
    """Whether a voice still fits the draft: same scenes and words, and the same timing."""
    if spec.get("layout") != "natural":
        return bool(spec.get("lines") == narration_lines(document))
    scenes = document["storyboard"]["scenes"]
    return (
        [(line["scene_id"], line["text"]) for line in spec["lines"]]
        == [(scene["id"], scene["narration"]["text"]) for scene in scenes]
        and report is not None
        and report.get("timeline") == draft_timeline(document)
    )


def check_natural_report(
    report: dict[str, Any],
    lines: list[dict[str, Any]],
    *,
    preserve_planned: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate a natural-layout report; return (timeline, recording segments)."""
    spoken = [line for line in lines if line["text"].strip()]
    reported = report.get("segments", [])
    if len(reported) != len(spoken):
        raise JobConflict("AI voice segments do not match the storyboard narration")
    speech: dict[str, float] = {}
    for line, segment in zip(spoken, reported, strict=True):
        length = float(segment["speech_s"])
        if (
            segment["scene_id"] != line["scene_id"]
            or segment["text"] != line["text"].strip()
            or not 0 < length <= MAX_SCENE_S
        ):
            raise JobConflict("AI voice segment does not match the storyboard narration")
        speech[line["scene_id"]] = length
    try:
        timeline = natural_layout(lines, speech, preserve_planned=preserve_planned)
    except ValueError as error:
        raise JobConflict(str(error)) from error
    if report.get("timeline") != timeline:
        raise JobConflict("AI voice timing differs from the natural layout")
    starts = {item["scene_id"]: item["start"] for item in timeline}
    segments = []
    for segment in reported:
        start = starts[segment["scene_id"]]
        if float(segment["start"]) != start or float(segment["end"]) != start + float(
            segment["speech_s"]
        ):
            raise JobConflict("AI voice segment is not placed at its scene start")
        segments.append({"start": start, "end": float(segment["end"]), "text": segment["text"]})
    return timeline, segments


def retime_draft(
    conn: Any, project_id: UUID, lines: list[dict[str, Any]], timeline: list[dict[str, Any]]
) -> bool:
    """Move the draft's scene timing onto the voiced timeline (plan item A).

    Skipped when the project left storyboard review, the draft is stale, or its scenes
    or words changed since the voice was requested; the voice then simply no longer
    matches and the author makes it again.
    """
    project = conn.execute(
        "SELECT status,is_fixture FROM projects WHERE id=%s FOR UPDATE", (project_id,)
    ).fetchone()
    if project is None or project["status"] != "storyboard_review":
        return False
    head = revision(conn, project_id)
    current = draft(conn, project_id, head)
    document = current["document"]
    scenes = document["storyboard"]["scenes"]
    if current["stale"] or [(s["id"], s["narration"]["text"]) for s in scenes] != [
        (line["scene_id"], line["text"]) for line in lines
    ]:
        return False
    if draft_timeline(document) == timeline:
        return False
    result = sealed_document(
        retimed(document, timeline), document["revision"], document["parent_hash"]
    )
    checked_document(result, synthetic=bool(project["is_fixture"]))
    version = current["version"] + 1
    save_draft(conn, project_id, version, head["revision"], result)
    conn.execute(
        "INSERT INTO project_events (project_id,event_type,payload) VALUES (%s,'draft.saved',%s)",
        (
            project_id,
            Jsonb(
                {"version": version, "base_revision": head["revision"], "reason": "voice_timing"}
            ),
        ),
    )
    return True


def check_report(report: dict[str, Any], lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    starts = {round(line["start"], 3): line for line in lines}
    segments = []
    for segment in report.get("segments", []):
        line = starts.get(round(float(segment["start"]), 3))
        if line is None or segment["text"] != line["text"].strip():
            raise JobConflict("AI voice segment does not match the storyboard narration")
        if not line["start"] <= float(segment["end"]) <= line["end"] + 0.001:
            raise JobConflict("AI voice segment overruns its scene")
        segments.append(
            {
                "start": float(segment["start"]),
                "end": float(segment["end"]),
                "text": segment["text"],
            }
        )
    return segments


def voice_transfers(
    conn: Any, job: dict[str, Any], attempt: dict[str, Any], store: ProjectStore
) -> dict[str, object]:
    from menumotion_api.safe_ingest import signer

    conn.execute(
        "UPDATE jobs SET transfer_until=clock_timestamp()+interval '30 seconds' WHERE id=%s",
        (job["id"],),
    )
    return {
        "request": job["spec"],
        "upload_url": signer(store).presigned_put_object(
            store.settings.s3_bucket, attempt["staging_key"], expires=timedelta(seconds=15)
        ),
    }


@router.post("/internal/jobs/{job_id}/complete-voice")
def complete_voice(
    job_id: UUID, token: Token, queue: QueueDep, store: ProjectStoreDep
) -> dict[str, Any]:
    with store.connection() as conn:
        job, attempt = queue.locked_attempt(conn, job_id, token)
        if job["kind"] != "ai_voice":
            raise JobConflict("Attempt is not an AI voice job")
        lines = job["spec"]["lines"]
        try:
            envelope = json.loads(read(store, attempt["staging_key"], MAX_ENVELOPE))
            raw = base64.b64decode(envelope["voice.wav"], validate=True)
            report = json.loads(base64.b64decode(envelope["voice.json"], validate=True))
        except (ValueError, KeyError, TypeError, binascii.Error) as error:
            raise JobConflict("AI voice result is malformed") from error
        if len(raw) > MAX_WAV:
            raise JobConflict("AI voice exceeds its size limit")
        natural = job["spec"].get("layout") == "natural"
        timeline: list[dict[str, Any]] = []
        if natural:
            timeline, segments = check_natural_report(
                report,
                lines,
                preserve_planned=job["spec"].get("timing_policy") == "planned-holds-v1",
            )
            check_wav(raw, timeline[-1]["end"])
        else:
            check_wav(raw, max(line["end"] for line in lines))
            segments = check_report(report, lines)
        sha = "sha256:" + __import__("hashlib").sha256(raw).hexdigest()
        existing = conn.execute(
            "SELECT id,producer FROM artifacts WHERE project_id=%s AND sha256=%s",
            (job["project_id"], sha),
        ).fetchone()
        if existing and existing["producer"] != PRODUCER:
            raise JobConflict("Existing audio has different provenance")
        artifact_id = existing["id"] if existing else uuid4()
        if not existing:
            key = f"projects/{job['project_id']}/objects/{sha[7:]}"
            store.store.put_object(
                store.settings.s3_bucket, key, io.BytesIO(raw), len(raw), content_type="audio/wav"
            )
            conn.execute(
                "INSERT INTO artifacts(id,project_id,sha256,object_key,mime,size_bytes,kind,"
                "classification,producer,tool_versions) "
                "VALUES (%s,%s,%s,%s,'audio/wav',%s,'derived','private',%s,%s)",
                (
                    artifact_id,
                    job["project_id"],
                    sha,
                    key,
                    len(raw),
                    PRODUCER,
                    Jsonb(
                        {
                            **report.get("tool_versions", {}),
                            "provenance": f"AI voice: Kokoro text-to-speech, voice "
                            f"{job['spec']['voice']}; not a human recording",
                        }
                    ),
                ),
            )
            conn.execute(
                "INSERT INTO composition_recordings"
                "(project_id,artifact_id,segments,transcript_status) VALUES (%s,%s,%s,'ai_voice') "
                "ON CONFLICT DO NOTHING",
                (job["project_id"], artifact_id, Jsonb(segments)),
            )
        conn.execute(
            "UPDATE ai_voices SET artifact_id=%s,report=%s WHERE project_id=%s AND job_id=%s",
            (artifact_id, Jsonb(report), job["project_id"], job_id),
        )
        if natural:
            retime_draft(conn, job["project_id"], lines, timeline)
        queue.end_attempt(conn, job, "succeeded")
        conn.execute(
            "UPDATE jobs SET status='succeeded',lease_until=NULL,result_artifact_id=%s WHERE id=%s",
            (artifact_id, job_id),
        )
        return {"artifact_id": str(artifact_id)}
