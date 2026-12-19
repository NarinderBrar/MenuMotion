ALTER TABLE source_items ADD CONSTRAINT source_project_identity UNIQUE(project_id,id);
CREATE TABLE source_profiles (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_item_id uuid NOT NULL,
    source_sha256 sha256_hash NOT NULL,
    runtime_version text NOT NULL,
    cache_key sha256_hash NOT NULL,
    cache_hit boolean NOT NULL DEFAULT false,
    report jsonb NOT NULL CHECK (jsonb_typeof(report)='object'),
    report_artifact_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(project_id,id), UNIQUE(project_id,source_item_id,cache_key),
    FOREIGN KEY(project_id,source_item_id) REFERENCES source_items(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,report_artifact_id) REFERENCES artifacts(project_id,id) ON DELETE CASCADE
);
CREATE INDEX source_profile_cache_idx ON source_profiles(project_id,cache_key);
CREATE TABLE source_text_chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    profile_id uuid NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal>=0),
    anchor jsonb NOT NULL CHECK (jsonb_typeof(anchor)='object'),
    content text NOT NULL CHECK (char_length(content)<=8192),
    search_vector tsvector GENERATED ALWAYS AS (to_tsvector('english'::regconfig,content)) STORED,
    UNIQUE(profile_id,ordinal),
    FOREIGN KEY(project_id,profile_id) REFERENCES source_profiles(project_id,id) ON DELETE CASCADE
);
CREATE INDEX source_text_search_idx ON source_text_chunks USING gin(search_vector);
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON source_profiles
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();
CREATE TRIGGER project_writable BEFORE INSERT OR UPDATE ON source_text_chunks
    FOR EACH ROW EXECUTE FUNCTION project_write_guard();

CREATE TRIGGER immutable_profile BEFORE UPDATE ON source_profiles
    FOR EACH ROW EXECUTE FUNCTION immutable_snapshot_guard();
