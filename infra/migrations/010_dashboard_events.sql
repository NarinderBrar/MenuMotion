-- Identity IDs are not commit ordered across projects. Public cursors use a
-- counter advanced under the existing project lock, in the event transaction.
ALTER TABLE projects ADD COLUMN event_sequence bigint NOT NULL DEFAULT 0 CHECK (event_sequence>=0);
ALTER TABLE project_events ADD COLUMN sequence bigint;
WITH numbered AS (
    SELECT id,row_number() OVER (PARTITION BY project_id ORDER BY id) AS n FROM project_events
) UPDATE project_events e SET sequence=n.n FROM numbered n WHERE n.id=e.id;
UPDATE projects p SET event_sequence=e.n FROM (
    SELECT project_id,max(sequence) AS n FROM project_events GROUP BY project_id
) e WHERE p.id=e.project_id;
ALTER TABLE project_events ALTER COLUMN sequence SET NOT NULL;
ALTER TABLE project_events ADD CONSTRAINT project_event_sequence UNIQUE(project_id,sequence);
CREATE FUNCTION sequence_project_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE projects SET event_sequence=event_sequence+1 WHERE id=NEW.project_id
        RETURNING event_sequence INTO NEW.sequence;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Project does not exist' USING ERRCODE='23503';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER event_sequence BEFORE INSERT ON project_events
    FOR EACH ROW EXECUTE FUNCTION sequence_project_event();
CREATE TRIGGER immutable_event BEFORE UPDATE ON project_events
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();

CREATE FUNCTION record_project_activity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status='deleting' THEN RETURN NEW; END IF;
    IF TG_OP='INSERT' THEN
        INSERT INTO project_events(project_id,event_type,payload)
            VALUES(NEW.id,'project.created',jsonb_build_object('status',NEW.status));
    ELSIF (NEW.title,NEW.status,NEW.job_revision) IS DISTINCT FROM
          (OLD.title,OLD.status,OLD.job_revision) THEN
        INSERT INTO project_events(project_id,event_type,payload)
            VALUES(NEW.id,'project.changed',jsonb_build_object('status',NEW.status));
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER dashboard_project AFTER INSERT OR UPDATE ON projects
    FOR EACH ROW EXECUTE FUNCTION record_project_activity();

CREATE FUNCTION record_job_activity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' OR (NEW.status,NEW.attempt_count,NEW.error) IS DISTINCT FROM
                        (OLD.status,OLD.attempt_count,OLD.error) THEN
        INSERT INTO project_events(project_id,event_type,payload)
            VALUES(NEW.project_id,'job.changed',jsonb_build_object(
                'job_id',NEW.id,'kind',NEW.kind,'status',NEW.status,'attempt',NEW.attempt_count));
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER dashboard_job AFTER INSERT OR UPDATE ON jobs
    FOR EACH ROW EXECUTE FUNCTION record_job_activity();

CREATE FUNCTION record_upload_activity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' OR NEW.status IS DISTINCT FROM OLD.status THEN
        INSERT INTO project_events(project_id,event_type,payload)
            VALUES(NEW.project_id,'upload.changed',jsonb_build_object(
                'upload_id',NEW.id,'status',NEW.status));
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER dashboard_upload AFTER INSERT OR UPDATE ON uploads
    FOR EACH ROW EXECUTE FUNCTION record_upload_activity();
CREATE INDEX jobs_recent_idx ON jobs(project_id,created_at DESC,id DESC);
