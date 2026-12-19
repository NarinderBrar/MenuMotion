-- Owner, 2026-11-20: 40 change batches per project (was 20); a regeneration that fails on
-- a provider problem still uses one, so 20 ran out within a day of testing.
ALTER TABLE projects ALTER COLUMN revision_count_limit SET DEFAULT 40;
UPDATE projects SET revision_count_limit = 40 WHERE revision_count_limit < 40;
