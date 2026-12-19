-- Sanitized diagnostics only: never persist rejected model output or source values.
ALTER TABLE llm_requests ADD COLUMN validation_issues jsonb NOT NULL DEFAULT '[]'
    CHECK (jsonb_typeof(validation_issues)='array' AND jsonb_array_length(validation_issues)<=12);
ALTER TABLE planning_requests
    ADD COLUMN failure jsonb CHECK (failure IS NULL OR jsonb_typeof(failure)='object'),
    ADD COLUMN retry_count integer NOT NULL DEFAULT 0 CHECK (retry_count BETWEEN 0 AND 3),
    ADD COLUMN evidence_pack_id uuid,
    ADD FOREIGN KEY(project_id,evidence_pack_id) REFERENCES evidence_packs(project_id,id);
