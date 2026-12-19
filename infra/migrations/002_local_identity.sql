-- Stable ownership starts before the rest of the project lifecycle (task 2.2).
CREATE TABLE users (
    id uuid PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO users (id) VALUES ('00000000-0000-4000-8000-000000000001');

ALTER TABLE local_profile
    ADD COLUMN user_id uuid NOT NULL
        DEFAULT '00000000-0000-4000-8000-000000000001'
        REFERENCES users(id),
    ADD CONSTRAINT reviewer_name_length CHECK (char_length(btrim(reviewer_name)) BETWEEN 1 AND 120),
    ADD CONSTRAINT reviewer_name_single_line CHECK (reviewer_name !~ '[[:cntrl:]]');

CREATE TABLE projects (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX projects_owner_id_idx ON projects(owner_id);
