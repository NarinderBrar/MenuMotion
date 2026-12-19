-- Editable intake state is separate from immutable parser/source evidence.
CREATE TABLE intake_sessions (
    project_id uuid PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    upload_id uuid NOT NULL,
    snapshot_id uuid,
    revision integer NOT NULL DEFAULT 1 CHECK (revision>0),
    target_revision integer NOT NULL CHECK (target_revision>=0),
    corrections jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(corrections)='object'),
    report jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(report)='object'),
    status text NOT NULL CHECK (status IN ('ingesting','parsing','needs_input','frozen')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(project_id,upload_id) REFERENCES uploads(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,snapshot_id) REFERENCES input_snapshots(project_id,id) ON DELETE CASCADE
);
CREATE TABLE frozen_intakes (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    snapshot_id uuid NOT NULL,
    content_hash sha256_hash NOT NULL,
    document jsonb NOT NULL CHECK (jsonb_typeof(document)='object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(project_id,id), UNIQUE(project_id,content_hash),
    FOREIGN KEY(project_id,snapshot_id) REFERENCES input_snapshots(project_id,id) ON DELETE CASCADE
);
-- A durable handoff, deliberately not a leased job until Phase 3's planner exists.
CREATE TABLE planning_requests (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    intake_id uuid NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'awaiting_implementation' CHECK (status='awaiting_implementation'),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(project_id,intake_id) REFERENCES frozen_intakes(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER immutable_intake BEFORE UPDATE ON frozen_intakes
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON intake_sessions
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON frozen_intakes
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON planning_requests
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
