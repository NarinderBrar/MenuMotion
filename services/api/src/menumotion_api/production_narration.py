"""Resolve an owner's immutable recording choice before reserving a production run."""

from typing import Any
from uuid import UUID

from menumotion_agent.composition import Segment
from menumotion_pipeline.queue import JobConflict
from psycopg.types.json import Jsonb

from menumotion_api.voice_options import NarrationChoice


def frozen_narration(conn: Any, pid: UUID) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT snapshot_id,document FROM frozen_intakes WHERE project_id=%s "
        "ORDER BY created_at DESC LIMIT 1",
        (pid,),
    ).fetchone()
    return row if isinstance(row, dict) else None


def uploaded_recording(conn: Any, pid: UUID) -> UUID | None:
    frozen = frozen_narration(conn, pid)
    files = frozen["document"]["report"].get("files", []) if frozen else []
    audio = [file for file in files if file["role"] == "voiceover" and file.get("kind") == "audio"]
    if len(audio) != 1 or frozen is None:
        return None
    file = audio[0]
    row = conn.execute(
        "SELECT a.id,a.mime FROM source_items s JOIN artifacts a "
        "ON a.project_id=s.project_id AND a.id=s.artifact_id "
        "WHERE s.project_id=%s AND s.id=%s AND s.snapshot_id=%s AND a.sha256=%s",
        (pid, UUID(file["source_id"]), frozen["snapshot_id"], file["sha256"]),
    ).fetchone()
    if row is None:
        raise JobConflict("Uploaded narration is unavailable")
    if row["mime"] not in {"audio/wav", "audio/x-wav", "audio/wave"}:
        raise JobConflict("Uploaded narration must be a WAV recording; choose an AI voice instead")
    return UUID(str(row["id"]))


def narration_artifact(
    conn: Any, pid: UUID, mode: str | None, supplied: UUID | None, document: dict[str, Any]
) -> UUID | None:
    """Resolve an explicit choice; never silently drop requested or stale narration."""
    from menumotion_api.ai_voice import voice_matches

    if mode is None and supplied is None:
        frozen = frozen_narration(conn, pid)
        choice = (frozen or {}).get("document", {}).get("report", {}).get("narration")
        mode = NarrationChoice.model_validate(choice).mode if choice else "silent"
    if mode == "silent":
        return None
    if mode == "uploaded" and supplied is None:
        supplied = uploaded_recording(conn, pid)
        if supplied is None:
            raise JobConflict("Choose an uploaded WAV recording or an AI voice before approval")
    if mode == "ai" or supplied is not None:
        row = conn.execute(
            "SELECT v.artifact_id,v.report,j.status,j.spec FROM ai_voices v JOIN jobs j "
            "ON j.project_id=v.project_id AND j.id=v.job_id WHERE v.project_id=%s "
            + ("AND v.artifact_id=%s " if supplied else "")
            + "ORDER BY v.created_at DESC LIMIT 1",
            (pid, supplied) if supplied else (pid,),
        ).fetchone()
        if mode == "ai" and (row is None or row["status"] != "succeeded" or not row["artifact_id"]):
            raise JobConflict(
                "The selected AI voice is not ready. Finish making the voice before approval"
            )
        if row is not None:
            if not voice_matches(row["spec"], row.get("report"), document):
                raise JobConflict("Narration changed. Make the AI voice again before approval")
            supplied = UUID(str(row["artifact_id"]))
    return supplied


def recording_choice(
    conn: Any, pid: UUID, artifact_id: UUID | None, supplied: list[Segment], *, bind: bool = False
) -> dict[str, Any]:
    if artifact_id is None:
        if supplied:
            raise JobConflict("Transcript requires a voiceover recording")
        return {"voiceover_artifact_id": None, "segments": []}
    artifact = conn.execute(
        "SELECT * FROM artifacts WHERE project_id=%s AND id=%s AND classification='private' "
        "AND mime IN ('audio/wav','audio/x-wav','audio/wave')",
        (pid, artifact_id),
    ).fetchone()
    if not artifact or not 0 < artifact["size_bytes"] <= 64 * 1024 * 1024:
        raise JobConflict("Voiceover must be a private project WAV of at most 64 MiB")
    baseline = conn.execute(
        "SELECT segments,transcript_status FROM composition_recordings "
        "WHERE project_id=%s AND artifact_id=%s",
        (pid, artifact_id),
    ).fetchone()
    status = "owner_supplied"
    segments = supplied
    if baseline:
        segments = [Segment.model_validate(s) for s in baseline["segments"]]
        status = baseline["transcript_status"]
        if supplied and supplied != segments:
            raise JobConflict("Recording transcript is immutable; upload a new recording")
    elif not segments:
        profile = conn.execute(
            "SELECT report FROM source_profiles WHERE project_id=%s AND source_sha256=%s "
            "AND report->>'kind'='audio' ORDER BY created_at DESC LIMIT 1",
            (pid, artifact["sha256"]),
        ).fetchone()
        if not profile:
            raise JobConflict("Supply an aligned transcript for the recording")
        segments = [
            Segment(start=c["anchor"]["start"], end=c["anchor"]["end"], text=c["text"])
            for c in profile["report"]["chunks"]
        ]
        status = "unreviewed"
    if any(a.end > b.start for a, b in zip(segments, segments[1:], strict=False)):
        raise JobConflict("Recording transcript segments overlap or are unordered")
    if bind and not baseline:
        conn.execute(
            "INSERT INTO composition_recordings(project_id,artifact_id,segments,transcript_status) "
            "VALUES (%s,%s,%s,%s)",
            (pid, artifact_id, Jsonb([s.model_dump() for s in segments]), status),
        )
    return {
        "voiceover_artifact_id": str(artifact_id),
        "segments": [s.model_dump() for s in segments],
    }
