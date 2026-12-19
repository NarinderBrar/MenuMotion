-- Immutable transcript binding and private composition results, independent of approval.
CREATE TABLE composition_recordings (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    artifact_id uuid NOT NULL,
    segments jsonb NOT NULL CHECK (jsonb_typeof(segments)='array'),
    transcript_status text NOT NULL CHECK (transcript_status IN ('owner_supplied','unreviewed')),
    PRIMARY KEY(project_id,artifact_id),
    FOREIGN KEY(project_id,artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON composition_recordings
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_recording BEFORE UPDATE ON composition_recordings
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE TABLE compositions (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    content_hash sha256_hash NOT NULL,
    job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    artifacts jsonb,
    PRIMARY KEY(project_id,content_hash)
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON compositions
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
