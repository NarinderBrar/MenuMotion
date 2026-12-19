-- Immutable media transformations remain separate from deduplicated blob provenance.
CREATE TABLE evidence_media_runs (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    intake_id uuid NOT NULL,
    job_id uuid NOT NULL,
    report_artifact_id uuid NOT NULL,
    document jsonb NOT NULL CHECK(jsonb_typeof(document)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(project_id,id), UNIQUE(project_id,job_id),
    FOREIGN KEY(project_id,intake_id) REFERENCES frozen_intakes(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,job_id) REFERENCES jobs(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,report_artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE TABLE evidence_media_items (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    run_id uuid NOT NULL,
    ordinal integer NOT NULL CHECK(ordinal BETWEEN 0 AND 3),
    source_item_id uuid NOT NULL,
    profile_id uuid NOT NULL,
    artifact_id uuid NOT NULL,
    document jsonb NOT NULL CHECK(jsonb_typeof(document)='object'),
    PRIMARY KEY(run_id,ordinal),
    FOREIGN KEY(project_id,run_id) REFERENCES evidence_media_runs(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,source_item_id) REFERENCES source_items(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,profile_id) REFERENCES source_profiles(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON evidence_media_runs
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON evidence_media_items
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_media_run BEFORE UPDATE ON evidence_media_runs
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE TRIGGER immutable_media_item BEFORE UPDATE ON evidence_media_items
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
