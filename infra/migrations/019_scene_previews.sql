-- Preview identity is independent of revision: unchanged scenes reuse their still.
CREATE TABLE scene_previews (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    scene_id text NOT NULL,
    content_hash sha256_hash NOT NULL,
    evidence_label text NOT NULL CHECK (evidence_label IN
        ('recorded_data','model_output','illustration','ai_illustration')),
    frame jsonb NOT NULL,
    status text NOT NULL CHECK (status IN ('queued','rendered','unsupported')),
    reason text,
    job_id uuid,
    artifact_id uuid,
    PRIMARY KEY(project_id,scene_id,content_hash),
    FOREIGN KEY(project_id,job_id) REFERENCES jobs(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE INDEX scene_previews_job ON scene_previews(job_id) WHERE artifact_id IS NULL;
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON scene_previews
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
