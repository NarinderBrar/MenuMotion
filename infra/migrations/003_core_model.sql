-- Core persistence only; leasing, approval and publication services arrive later.
CREATE DOMAIN sha256_hash AS text CHECK (VALUE ~ '^sha256:[0-9a-f]{64}$');

ALTER TABLE projects
    ADD COLUMN title text NOT NULL DEFAULT 'Untitled project' CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    ADD COLUMN status text NOT NULL DEFAULT 'created' CHECK (status IN (
        'created', 'ingesting', 'needs_input', 'planning', 'storyboard_review',
        'generating', 'final_review', 'deleting'
    )),
    ADD COLUMN is_fixture boolean NOT NULL DEFAULT false,
    ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();

CREATE FUNCTION project_state_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'created' THEN
            RAISE EXCEPTION 'Projects must start in created state' USING ERRCODE = '23514';
        END IF;
    ELSIF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'deleting' THEN
            RAISE EXCEPTION 'Project deletion requires recorded deletion intent' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    ELSE
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
            RAISE EXCEPTION 'Project identity and owner are immutable' USING ERRCODE = '23514';
        END IF;
        IF OLD.is_fixture AND NOT NEW.is_fixture THEN
            RAISE EXCEPTION 'Synthetic fixture classification cannot be removed' USING ERRCODE = '23514';
        END IF;
        IF NEW.status <> OLD.status AND NOT (
            NEW.status = 'deleting' OR
            (OLD.status = 'created' AND NEW.status = 'ingesting') OR
            (OLD.status = 'ingesting' AND NEW.status IN ('needs_input', 'planning')) OR
            (OLD.status = 'needs_input' AND NEW.status = 'ingesting') OR
            (OLD.status = 'planning' AND NEW.status IN ('needs_input', 'storyboard_review')) OR
            (OLD.status = 'storyboard_review' AND NEW.status IN ('planning', 'generating')) OR
            (OLD.status = 'generating' AND NEW.status IN ('storyboard_review', 'final_review')) OR
            (OLD.status = 'final_review' AND NEW.status = 'storyboard_review')
        ) THEN
            RAISE EXCEPTION 'Illegal project state transition: % -> %', OLD.status, NEW.status USING ERRCODE = '23514';
        END IF;
        NEW.updated_at = now();
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER project_state BEFORE INSERT OR UPDATE OR DELETE ON projects
    FOR EACH ROW EXECUTE FUNCTION project_state_guard();

CREATE TABLE artifacts (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    sha256 sha256_hash NOT NULL,
    object_key text NOT NULL UNIQUE,
    mime text NOT NULL CHECK (length(mime) > 0),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    kind text NOT NULL CHECK (kind IN ('original', 'derived')),
    classification text NOT NULL DEFAULT 'private' CHECK (classification IN ('private', 'public')),
    producer text NOT NULL CHECK (length(producer) > 0),
    tool_versions jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(tool_versions) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id), UNIQUE (project_id, sha256),
    CHECK (kind <> 'original' OR classification = 'private'),
    CHECK (object_key = 'projects/' || project_id::text || '/objects/' || substring(sha256 from 8))
);

CREATE FUNCTION artifact_identity_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.id, NEW.project_id, NEW.sha256, NEW.object_key, NEW.kind, NEW.size_bytes,
        NEW.mime, NEW.producer, NEW.tool_versions, NEW.created_at)
       IS DISTINCT FROM
       (OLD.id, OLD.project_id, OLD.sha256, OLD.object_key, OLD.kind, OLD.size_bytes,
        OLD.mime, OLD.producer, OLD.tool_versions, OLD.created_at) THEN
        RAISE EXCEPTION 'Artifact identity and provenance are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER artifact_identity BEFORE UPDATE ON artifacts FOR EACH ROW EXECUTE FUNCTION artifact_identity_guard();

CREATE TABLE artifact_parents (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    artifact_id uuid NOT NULL,
    parent_id uuid NOT NULL,
    PRIMARY KEY (project_id, artifact_id, parent_id),
    CHECK (artifact_id <> parent_id),
    FOREIGN KEY (project_id, artifact_id) REFERENCES artifacts(project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, parent_id) REFERENCES artifacts(project_id, id) ON DELETE CASCADE
);

CREATE TABLE uploads (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    object_key text NOT NULL UNIQUE,
    filename text NOT NULL CHECK (length(filename) > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'complete', 'failed')),
    sha256 sha256_hash,
    size_bytes bigint CHECK (size_bytes >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id),
    CHECK (starts_with(object_key, 'projects/' || project_id::text || '/'))
);
CREATE TABLE input_snapshots (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    upload_id uuid NOT NULL,
    content_hash sha256_hash NOT NULL,
    manifest jsonb NOT NULL CHECK (jsonb_typeof(manifest) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id),
    FOREIGN KEY (project_id, upload_id) REFERENCES uploads(project_id, id) ON DELETE CASCADE
);
CREATE TABLE source_items (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    snapshot_id uuid NOT NULL,
    artifact_id uuid NOT NULL,
    role text NOT NULL CHECK (length(role) > 0),
    metadata jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(metadata) = 'object'),
    UNIQUE (project_id, id),
    FOREIGN KEY (project_id, snapshot_id) REFERENCES input_snapshots(project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, artifact_id) REFERENCES artifacts(project_id, id) ON DELETE CASCADE
);
CREATE TABLE evidence_items (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_item_id uuid NOT NULL,
    evidence_key text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('claim', 'figure', 'equation', 'dataset')),
    document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    UNIQUE (project_id, evidence_key),
    FOREIGN KEY (project_id, source_item_id) REFERENCES source_items(project_id, id) ON DELETE CASCADE
);
CREATE TABLE project_revisions (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    revision integer NOT NULL CHECK (revision > 0),
    parent_revision integer,
    document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    content_hash sha256_hash NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, revision),
    CHECK (parent_revision < revision),
    FOREIGN KEY (project_id, parent_revision) REFERENCES project_revisions(project_id, revision) ON DELETE CASCADE
);
CREATE TABLE scene_revisions (
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    scene_id text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    project_revision integer NOT NULL,
    content_hash sha256_hash NOT NULL,
    document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    PRIMARY KEY (project_id, scene_id, revision),
    FOREIGN KEY (project_id, project_revision) REFERENCES project_revisions(project_id, revision) ON DELETE CASCADE
);
CREATE TABLE change_proposals (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    revision integer NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
    proposal jsonb NOT NULL CHECK (jsonb_typeof(proposal) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, revision) REFERENCES project_revisions(project_id, revision) ON DELETE CASCADE
);
CREATE TABLE generation_runs (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    revision integer NOT NULL,
    status text NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'running', 'complete', 'failed', 'cancelled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id),
    FOREIGN KEY (project_id, revision) REFERENCES project_revisions(project_id, revision) ON DELETE CASCADE
);
CREATE TABLE candidates (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    generation_run_id uuid NOT NULL,
    content_hash sha256_hash NOT NULL,
    manifest jsonb NOT NULL CHECK (jsonb_typeof(manifest) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id),
    FOREIGN KEY (project_id, generation_run_id) REFERENCES generation_runs(project_id, id) ON DELETE CASCADE
);
CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    revision integer,
    kind text NOT NULL,
    pool text NOT NULL CHECK (pool IN ('ingest', 'cpu', 'gpu')),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'leased', 'succeeded', 'failed', 'cancelled')),
    spec jsonb NOT NULL CHECK (jsonb_typeof(spec) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id),
    FOREIGN KEY (project_id, revision) REFERENCES project_revisions(project_id, revision) ON DELETE CASCADE
);
CREATE TABLE job_attempts (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    job_id uuid NOT NULL,
    attempt integer NOT NULL CHECK (attempt > 0),
    status text NOT NULL CHECK (status IN ('leased', 'succeeded', 'failed', 'expired', 'cancelled')),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (job_id, attempt),
    FOREIGN KEY (project_id, job_id) REFERENCES jobs(project_id, id) ON DELETE CASCADE
);
CREATE TABLE checks (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    target_hash sha256_hash NOT NULL,
    code text NOT NULL,
    severity text NOT NULL CHECK (severity IN ('info', 'warning', 'error', 'critical')),
    passed boolean NOT NULL,
    details jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(details) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE approvals (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    target_hash sha256_hash NOT NULL,
    scope text NOT NULL CHECK (scope IN ('storyboard', 'scene', 'final', 'publication')),
    reviewer_id uuid NOT NULL REFERENCES users(id),
    reviewer_name text NOT NULL CHECK (char_length(btrim(reviewer_name)) BETWEEN 1 AND 120),
    invalidated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE publication_releases (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    candidate_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    status text NOT NULL DEFAULT 'building' CHECK (status IN ('building', 'ready', 'live', 'unpublished', 'failed')),
    is_current boolean NOT NULL DEFAULT false,
    manifest jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(manifest) = 'object'),
    manifest_hash sha256_hash,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, version),
    CHECK (NOT is_current OR status = 'live'),
    CHECK (status IN ('building', 'failed') OR manifest_hash IS NOT NULL),
    FOREIGN KEY (project_id, candidate_id) REFERENCES candidates(project_id, id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX publication_current_idx ON publication_releases(project_id) WHERE is_current;

CREATE FUNCTION release_state_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE fixture boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'live' THEN
            RAISE EXCEPTION 'Unpublish a live release before removing its record' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    ELSIF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'building' THEN
            RAISE EXCEPTION 'Releases must start in building state' USING ERRCODE = '23514';
        END IF;
    ELSE
        IF (NEW.id, NEW.project_id, NEW.candidate_id, NEW.version) IS DISTINCT FROM
           (OLD.id, OLD.project_id, OLD.candidate_id, OLD.version) THEN
            RAISE EXCEPTION 'Release identity is immutable' USING ERRCODE = '23514';
        END IF;
        IF OLD.status <> 'building' AND (NEW.manifest, NEW.manifest_hash) IS DISTINCT FROM (OLD.manifest, OLD.manifest_hash) THEN
            RAISE EXCEPTION 'Ready release manifests are immutable' USING ERRCODE = '23514';
        END IF;
        IF NEW.status <> OLD.status AND NOT (
            (OLD.status = 'building' AND NEW.status IN ('ready', 'failed')) OR
            (OLD.status = 'ready' AND NEW.status IN ('live', 'failed')) OR
            (OLD.status = 'live' AND NEW.status = 'unpublished') OR
            (OLD.status = 'unpublished' AND NEW.status = 'live')
        ) THEN
            RAISE EXCEPTION 'Illegal release state transition' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.status = 'live' THEN
        SELECT is_fixture INTO fixture FROM projects WHERE id = NEW.project_id;
        IF fixture THEN
            RAISE EXCEPTION 'Synthetic fixtures cannot go live' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER release_state BEFORE INSERT OR UPDATE OR DELETE ON publication_releases
    FOR EACH ROW EXECUTE FUNCTION release_state_guard();

CREATE TABLE llm_calls (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    stage text NOT NULL, model text NOT NULL, prompt_version text NOT NULL,
    tokens_in bigint NOT NULL DEFAULT 0 CHECK (tokens_in >= 0),
    tokens_out bigint NOT NULL DEFAULT 0 CHECK (tokens_out >= 0),
    cost_microusd bigint NOT NULL DEFAULT 0 CHECK (cost_microusd >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, id)
);
CREATE TABLE budget_ledger (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    llm_call_id uuid,
    kind text NOT NULL CHECK (kind IN ('reserve', 'charge', 'release')),
    amount_microusd bigint NOT NULL CHECK (amount_microusd >= 0),
    idempotency_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, idempotency_key),
    FOREIGN KEY (project_id, llm_call_id) REFERENCES llm_calls(project_id, id) ON DELETE CASCADE
);
CREATE TABLE project_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    event_type text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX project_events_resume_idx ON project_events(project_id, id);

CREATE FUNCTION immutable_snapshot_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW IS DISTINCT FROM OLD THEN
        RAISE EXCEPTION 'Frozen snapshots require a new revision' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
DO $$
DECLARE table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY['input_snapshots', 'project_revisions', 'scene_revisions', 'candidates'] LOOP
        EXECUTE format('CREATE TRIGGER immutable_snapshot BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard()', table_name);
    END LOOP;
END $$;

-- FOR SHARE serializes child writes against deletion intent, including direct SQL.
CREATE FUNCTION project_write_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE current_status text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.project_id IS DISTINCT FROM OLD.project_id THEN
        RAISE EXCEPTION 'Records cannot move between projects' USING ERRCODE = '23514';
    END IF;
    SELECT status INTO current_status FROM projects WHERE id = NEW.project_id FOR SHARE;
    IF current_status IS NULL THEN
        RAISE EXCEPTION 'Project does not exist' USING ERRCODE = '23503';
    END IF;
    IF current_status = 'deleting' THEN
        RAISE EXCEPTION 'Project is being deleted' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
DO $$
DECLARE table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'artifacts', 'artifact_parents', 'uploads', 'input_snapshots', 'source_items',
        'evidence_items', 'project_revisions', 'scene_revisions', 'change_proposals',
        'generation_runs', 'candidates', 'jobs', 'job_attempts', 'checks', 'approvals',
        'publication_releases', 'llm_calls', 'budget_ledger', 'project_events'
    ] LOOP
        EXECUTE format('CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION project_write_guard()', table_name);
    END LOOP;
END $$;
