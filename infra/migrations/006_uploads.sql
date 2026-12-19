-- Retryable synthetic uploads; verified bytes use a separate content-addressed key.
ALTER TABLE projects ADD COLUMN upload_creation_key text;
CREATE UNIQUE INDEX project_upload_creation_idx ON projects(owner_id, upload_creation_key)
    WHERE upload_creation_key IS NOT NULL;
ALTER TABLE uploads
    ADD COLUMN idempotency_key text,
    ADD COLUMN declared_sha256 sha256_hash,
    ADD COLUMN declared_size bigint CHECK (declared_size BETWEEN 1 AND 262144000),
    ADD COLUMN preferences jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(preferences) = 'object'),
    ADD COLUMN transfer_until timestamptz,
    ADD COLUMN artifact_id uuid,
    ADD CONSTRAINT upload_request_unique UNIQUE(project_id, idempotency_key),
    ADD CONSTRAINT upload_artifact_project FOREIGN KEY(project_id, artifact_id)
        REFERENCES artifacts(project_id, id) ON DELETE CASCADE;
