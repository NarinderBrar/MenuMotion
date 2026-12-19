-- AI voice (owner, 2026-11-12): Kokoro turns the storyboard narration into a voiceover
-- WAV the author listens to and may use for production. The WAV is a private artifact;
-- its timed segments also go to composition_recordings (transcript_status 'ai_voice').
CREATE TABLE ai_voices (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    revision integer NOT NULL CHECK (revision >= 1),
    job_id uuid NOT NULL,
    voice text NOT NULL CHECK (voice ~ '^[a-z]{2}_[a-z]{2,20}$'),
    artifact_id uuid,
    report jsonb CHECK (report IS NULL OR jsonb_typeof(report) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, job_id),
    FOREIGN KEY (project_id, job_id) REFERENCES jobs(project_id, id) ON DELETE CASCADE
);
CREATE INDEX ai_voices_recent ON ai_voices (project_id, created_at DESC);
ALTER TABLE composition_recordings DROP CONSTRAINT composition_recordings_transcript_status_check;
ALTER TABLE composition_recordings ADD CONSTRAINT composition_recordings_transcript_status_check
    CHECK (transcript_status IN ('owner_supplied','unreviewed','ai_voice'));
