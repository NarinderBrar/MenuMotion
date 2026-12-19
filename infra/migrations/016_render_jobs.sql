-- Immutable project-scoped chunk results; job kinds are open text in the queue.
CREATE TABLE render_cache (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    cache_key sha256_hash NOT NULL,
    artifact_id uuid NOT NULL,
    result jsonb NOT NULL CHECK (jsonb_typeof(result)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,cache_key),
    FOREIGN KEY(project_id,artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON render_cache
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_render_cache BEFORE UPDATE ON render_cache
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
