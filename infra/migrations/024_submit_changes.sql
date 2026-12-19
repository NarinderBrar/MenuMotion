-- Review proposals are separate from immutable revision documents.
ALTER TABLE projects ADD COLUMN revision_count_limit integer NOT NULL DEFAULT 20
    CHECK (revision_count_limit >= 0),
    ADD COLUMN revision_spend_limit_microusd bigint NOT NULL DEFAULT 1000000
    CHECK (revision_spend_limit_microusd >= 0);
CREATE TABLE change_request_drafts (
    project_id uuid PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    generation integer NOT NULL CHECK(generation > 0),
    requests jsonb NOT NULL CHECK(jsonb_typeof(requests)='array')
);
CREATE TABLE change_batches (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    id uuid NOT NULL,
    idempotency_key text NOT NULL,
    request_hash sha256_hash NOT NULL,
    frozen_revision integer NOT NULL,
    state text NOT NULL CHECK(state IN ('pending','ready','resolved')),
    requests jsonb NOT NULL CHECK(jsonb_typeof(requests)='array'),
    preparation_hash sha256_hash,
    direct_diff jsonb NOT NULL CHECK(jsonb_typeof(direct_diff)='object'),
    proposals jsonb NOT NULL DEFAULT '[]' CHECK(jsonb_typeof(proposals)='array'),
    reserved_microusd bigint NOT NULL DEFAULT 0 CHECK(reserved_microusd >= 0),
    resolution jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,id),
    UNIQUE(project_id,idempotency_key),
    FOREIGN KEY(project_id,frozen_revision) REFERENCES project_revisions(project_id,revision)
        ON DELETE CASCADE
);
-- Only one unresolved batch per project; no stale proposal can race a later submission.
CREATE UNIQUE INDEX change_batch_open ON change_batches(project_id) WHERE state != 'resolved';
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON change_batches
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON change_request_drafts
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
