-- Durable local queue. Worker tokens are opaque; only SHA-256 digests are stored.
ALTER TABLE projects ADD COLUMN job_revision integer NOT NULL DEFAULT 0 CHECK (job_revision >= 0);
ALTER TABLE jobs
    ADD COLUMN idempotency_key text,
    ADD COLUMN attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    ADD COLUMN max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 5),
    ADD COLUMN available_at timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN deadline timestamptz NOT NULL DEFAULT (now() + interval '5 minutes'),
    ADD COLUMN lease_until timestamptz,
    ADD COLUMN current_attempt_id uuid,
    ADD COLUMN target_revision integer NOT NULL DEFAULT 0 CHECK (target_revision >= 0),
    ADD COLUMN transfer_until timestamptz,
    ADD COLUMN timeout_seconds integer NOT NULL DEFAULT 300 CHECK (timeout_seconds BETWEEN 1 AND 3600),
    ADD COLUMN error text,
    ADD COLUMN result_artifact_id uuid,
    ADD CONSTRAINT job_result_project FOREIGN KEY (project_id, result_artifact_id)
        REFERENCES artifacts(project_id, id) ON DELETE CASCADE,
    ADD CONSTRAINT job_idempotency UNIQUE (project_id, idempotency_key);
ALTER TABLE job_attempts
    ADD COLUMN token_hash text UNIQUE,
    ADD COLUMN token_expires_at timestamptz,
    ADD COLUMN staging_key text,
    ADD COLUMN error text;
CREATE INDEX jobs_ready_idx ON jobs(pool, available_at, created_at) WHERE status = 'queued';
CREATE INDEX jobs_lease_idx ON jobs(lease_until) WHERE status = 'leased';
CREATE TABLE worker_sessions (
    token_hash text PRIMARY KEY,
    pool text NOT NULL CHECK (pool IN ('ingest', 'cpu', 'gpu')),
    expires_at timestamptz NOT NULL
);

-- Revision inserts advance a fence while holding the same project lock as workers.
CREATE FUNCTION advance_job_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE projects SET job_revision = greatest(job_revision, NEW.revision) WHERE id = NEW.project_id;
    RETURN NEW;
END $$;
CREATE TRIGGER job_revision AFTER INSERT ON project_revisions
    FOR EACH ROW EXECUTE FUNCTION advance_job_revision();
UPDATE projects SET job_revision = revisions.revision FROM
    (SELECT project_id, max(revision) AS revision FROM project_revisions GROUP BY project_id) revisions
    WHERE projects.id = revisions.project_id;
