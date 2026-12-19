-- Autosave history is distinct from frozen project/scene revisions.
ALTER TABLE project_revisions ADD COLUMN restored_from_revision integer,
    ADD FOREIGN KEY(project_id,restored_from_revision)
        REFERENCES project_revisions(project_id,revision) ON DELETE CASCADE,
    ADD CHECK(restored_from_revision IS NULL OR restored_from_revision < revision);
ALTER TABLE scene_revisions ADD COLUMN parent_revision integer,
    ADD FOREIGN KEY(project_id,scene_id,parent_revision)
        REFERENCES scene_revisions(project_id,scene_id,revision) ON DELETE CASCADE,
    ADD CHECK(parent_revision IS NULL OR parent_revision < revision);

CREATE TABLE project_draft_versions (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    version integer NOT NULL CHECK(version>0),
    base_revision integer NOT NULL,
    document jsonb NOT NULL CHECK(jsonb_typeof(document)='object'),
    content_hash sha256_hash NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,version),
    FOREIGN KEY(project_id,base_revision)
        REFERENCES project_revisions(project_id,revision) ON DELETE CASCADE
);
CREATE TABLE revision_requests (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    idempotency_key text NOT NULL,
    request_hash sha256_hash NOT NULL,
    result jsonb NOT NULL CHECK(jsonb_typeof(result)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,idempotency_key)
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON project_draft_versions
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON revision_requests
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_draft_version BEFORE UPDATE ON project_draft_versions
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE TRIGGER immutable_revision_request BEFORE UPDATE ON revision_requests
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
