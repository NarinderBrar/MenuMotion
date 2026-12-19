-- Live step for a change batch being prepared on the host dispatcher (2026-11-20), so
-- Studio can say which scene and sub-step a regeneration is on, as planning already does.
ALTER TABLE change_batches ADD COLUMN progress jsonb
    CHECK (progress IS NULL OR jsonb_typeof(progress) = 'object');
