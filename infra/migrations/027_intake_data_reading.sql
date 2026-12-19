-- Plan 3.13 (owner, 2026-11-13): an agent reads the uploaded tables once per intake and
-- proposes labels, row splits and units. NULL means the reading has not been requested
-- (no host agent route ran); the intake then relies on its filename rules.
ALTER TABLE intake_sessions ADD COLUMN data_decisions jsonb
    CHECK (data_decisions IS NULL OR jsonb_typeof(data_decisions) = 'object');
