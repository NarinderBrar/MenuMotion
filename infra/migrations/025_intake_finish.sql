-- Durable dispatch and review-only role proposals. Frozen documents stay immutable.
ALTER TABLE intake_sessions ADD COLUMN role_suggestions jsonb NOT NULL DEFAULT '{}';
ALTER TABLE planning_requests DROP CONSTRAINT planning_requests_status_check;
-- Convert existing rows before the narrower constraint is added.
UPDATE planning_requests SET status='queued' WHERE status='awaiting_implementation';
ALTER TABLE planning_requests ALTER COLUMN status SET DEFAULT 'queued';
ALTER TABLE planning_requests ADD CONSTRAINT planning_requests_status_check
    CHECK (status IN ('queued','running','succeeded','not_started'));
ALTER TABLE planning_requests ADD COLUMN message text;
ALTER TABLE planning_requests ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();
