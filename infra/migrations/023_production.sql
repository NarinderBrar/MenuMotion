-- Production snapshots and reservations are immutable; orchestration uses the existing queue.
CREATE TABLE production_snapshots (
 project_id uuid NOT NULL,
 run_id uuid NOT NULL,
 document jsonb NOT NULL,
 selection jsonb NOT NULL,
 graph jsonb NOT NULL,
 estimate jsonb NOT NULL,
 narration jsonb NOT NULL,
 reserved_microusd bigint NOT NULL CHECK (reserved_microusd >= 0),
 PRIMARY KEY(project_id,run_id),
 FOREIGN KEY(project_id,run_id) REFERENCES generation_runs(project_id,id) ON DELETE CASCADE
);
CREATE TRIGGER immutable_production BEFORE UPDATE ON production_snapshots
 FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON production_snapshots
 FOR EACH ROW EXECUTE FUNCTION project_write_guard();
ALTER TABLE generation_runs ADD COLUMN composition_hash sha256_hash;
CREATE UNIQUE INDEX one_active_production ON generation_runs(project_id)
 WHERE status IN ('planned','running','failed');
