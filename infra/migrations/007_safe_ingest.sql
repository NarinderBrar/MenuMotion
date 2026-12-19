ALTER TABLE job_attempts ADD COLUMN ingest_manifest jsonb CHECK (jsonb_typeof(ingest_manifest) = 'object');
CREATE UNIQUE INDEX input_snapshot_upload_idx ON input_snapshots(upload_id);
