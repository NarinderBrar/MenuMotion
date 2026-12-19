-- The AI reads the manuscript right after ingestion, before the author answers the Check
-- screen (2026-11-16). One row per project: the latest reading and its short brief.
CREATE TABLE paper_readings (
    project_id uuid PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    snapshot_id uuid NOT NULL,
    sources_hash sha256_hash NOT NULL,
    brief_rules text NOT NULL,
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    completed integer NOT NULL DEFAULT 0 CHECK (completed >= 0),
    total integer NOT NULL DEFAULT 0 CHECK (total >= 0),
    message text,
    brief jsonb CHECK (brief IS NULL OR jsonb_typeof(brief) = 'object'),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON paper_readings
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
