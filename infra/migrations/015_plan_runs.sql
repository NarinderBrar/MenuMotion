-- Task 3.3: immutable record of each accepted initial combined plan.
CREATE TABLE plan_runs (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    evidence_pack_id uuid NOT NULL,
    gateway_request_id uuid NOT NULL,
    revision integer NOT NULL CHECK(revision>0),
    catalog_digest sha256_hash NOT NULL,
    prompt_version text NOT NULL,
    prefix_digest sha256_hash NOT NULL,
    document jsonb NOT NULL CHECK(jsonb_typeof(document)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(project_id,id),
    UNIQUE(project_id,revision),
    FOREIGN KEY(project_id,evidence_pack_id) REFERENCES evidence_packs(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,gateway_request_id) REFERENCES llm_requests(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,revision) REFERENCES project_revisions(project_id,revision) ON DELETE CASCADE
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON plan_runs
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_plan_run BEFORE UPDATE ON plan_runs
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
