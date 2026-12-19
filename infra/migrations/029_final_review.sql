-- Final review (plan 5.2/5.3): per-scene acceptances and the final approval reuse the
-- approvals table. A scene acceptance is bound to the scene's content hash in a produced
-- candidate; redoing a scene changes its hash, so only that acceptance stops counting.
ALTER TABLE approvals
    ADD COLUMN candidate_id uuid,
    ADD COLUMN scene_id text CHECK (scene_id IS NULL OR char_length(scene_id) BETWEEN 1 AND 64),
    ADD COLUMN comment text CHECK (comment IS NULL OR char_length(comment) <= 2000);
CREATE INDEX approvals_project_scope ON approvals (project_id, scope, created_at DESC);
