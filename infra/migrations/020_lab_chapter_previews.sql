-- Task 4.7.8: immutable lab chapter thumbnails keyed by the chapter's content hash.
-- Pending/failed state is read from the jobs table; unsupported chapters need no row.
CREATE TABLE lab_chapter_previews (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chapter_id text NOT NULL CHECK (chapter_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'),
    content_hash sha256_hash NOT NULL,
    artifact_id uuid NOT NULL,
    report jsonb NOT NULL CHECK (jsonb_typeof(report)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,chapter_id,content_hash),
    FOREIGN KEY(project_id,artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON lab_chapter_previews
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_lab_chapter_previews BEFORE UPDATE ON lab_chapter_previews
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE INDEX lab_thumbnail_jobs ON jobs(project_id,(spec->>'content_hash'))
    WHERE kind='lab_thumbnail';
