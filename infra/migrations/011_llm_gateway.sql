-- Local gateway accounting is simulated; no provider credentials or transport.
ALTER TABLE projects ADD COLUMN llm_cap_microusd bigint NOT NULL DEFAULT 3000000
    CHECK(llm_cap_microusd BETWEEN 0 AND 1000000000);
CREATE TABLE llm_requests (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    idempotency_key text NOT NULL,
    cache_key sha256_hash NOT NULL,
    target_revision integer NOT NULL CHECK(target_revision>=0),
    stage text NOT NULL,
    prompt_version text NOT NULL,
    schema_hash sha256_hash NOT NULL,
    status text NOT NULL CHECK(status IN ('running','succeeded','cached','failed')),
    result jsonb,
    error_code text,
    message text,
    deadline timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE(project_id,id), UNIQUE(project_id,idempotency_key),
    CHECK(result IS NULL OR jsonb_typeof(result)='object'),
    CHECK((status='running')=(finished_at IS NULL))
);
ALTER TABLE llm_calls
    ADD COLUMN request_id uuid,
    ADD COLUMN attempt integer CHECK(attempt BETWEEN 1 AND 3),
    ADD COLUMN provider text NOT NULL DEFAULT 'legacy',
    ADD COLUMN effort text,
    ADD COLUMN status text NOT NULL DEFAULT 'legacy',
    ADD COLUMN reserved_microusd bigint NOT NULL DEFAULT 0 CHECK(reserved_microusd>=0),
    ADD COLUMN cache_read_input_tokens bigint NOT NULL DEFAULT 0 CHECK(cache_read_input_tokens>=0),
    ADD COLUMN cache_creation_input_tokens bigint NOT NULL DEFAULT 0 CHECK(cache_creation_input_tokens>=0),
    ADD COLUMN is_simulated boolean NOT NULL DEFAULT true CHECK(is_simulated),
    ADD COLUMN usage_confirmed boolean NOT NULL DEFAULT false,
    ADD COLUMN stop_reason text,
    ADD COLUMN error_code text,
    ADD COLUMN finished_at timestamptz,
    ADD CONSTRAINT llm_request_project FOREIGN KEY(project_id,request_id)
        REFERENCES llm_requests(project_id,id) ON DELETE CASCADE,
    ADD CONSTRAINT llm_attempt_unique UNIQUE(request_id,attempt);
CREATE TABLE llm_cache (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    cache_key sha256_hash NOT NULL,
    call_id uuid NOT NULL,
    result jsonb NOT NULL CHECK(jsonb_typeof(result)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,cache_key),
    FOREIGN KEY(project_id,call_id) REFERENCES llm_calls(project_id,id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX llm_active_cache_idx ON llm_requests(project_id,cache_key) WHERE status='running';
CREATE INDEX llm_request_recent_idx ON llm_requests(project_id,created_at DESC,id DESC);
CREATE INDEX llm_budget_project_idx ON budget_ledger(project_id);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON llm_requests
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON llm_cache
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_llm_cache BEFORE UPDATE ON llm_cache
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE TRIGGER immutable_budget_entry BEFORE UPDATE ON budget_ledger
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
