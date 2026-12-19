-- Immutable canonical CSV results, scoped to the owning project.
CREATE TABLE canonical_results (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    dataset_hash sha256_hash NOT NULL,
    builder_version text NOT NULL CHECK (length(builder_version) BETWEEN 1 AND 128),
    artifact_id uuid NOT NULL,
    sha256 sha256_hash NOT NULL,
    metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,dataset_hash,builder_version),
    FOREIGN KEY(project_id,artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE INDEX canonical_results_by_hash ON canonical_results(project_id,sha256);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON canonical_results
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_canonical_results BEFORE UPDATE ON canonical_results
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();

CREATE TABLE canonical_result_requests (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    request_key text NOT NULL CHECK (request_key ~ '^[A-Za-z0-9_-]{8,128}$'),
    evidence_pack_id uuid NOT NULL,
    result jsonb NOT NULL CHECK (jsonb_typeof(result)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,request_key),
    FOREIGN KEY(project_id,evidence_pack_id) REFERENCES evidence_packs(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON canonical_result_requests
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_canonical_result_requests BEFORE UPDATE ON canonical_result_requests
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
