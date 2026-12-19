-- Source-scoped evidence identities and immutable local preview bundles.
ALTER TABLE evidence_items ADD CONSTRAINT evidence_project_identity UNIQUE(project_id,id);
CREATE TABLE evidence_packs (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    intake_id uuid NOT NULL,
    gateway_request_id uuid NOT NULL,
    target_revision integer NOT NULL CHECK(target_revision>=0),
    content_hash sha256_hash NOT NULL,
    document jsonb NOT NULL CHECK(jsonb_typeof(document)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(project_id,id), UNIQUE(project_id,content_hash),
    FOREIGN KEY(project_id,intake_id) REFERENCES frozen_intakes(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,gateway_request_id) REFERENCES llm_requests(project_id,id) ON DELETE CASCADE
);
CREATE TABLE evidence_pack_members (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    pack_id uuid NOT NULL,
    evidence_id uuid NOT NULL,
    PRIMARY KEY(pack_id,evidence_id),
    FOREIGN KEY(project_id,pack_id) REFERENCES evidence_packs(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,evidence_id) REFERENCES evidence_items(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON evidence_packs
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON evidence_pack_members
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER immutable_evidence BEFORE UPDATE ON evidence_items
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE TRIGGER immutable_evidence_pack BEFORE UPDATE ON evidence_packs
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
