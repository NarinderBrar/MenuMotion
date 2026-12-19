-- Foundation only: project/job schemas arrive in tasks 2.2 and 2.3.
CREATE TABLE local_profile (
    id integer PRIMARY KEY CHECK (id = 1),
    reviewer_name text NOT NULL
);

CREATE TABLE worker_heartbeats (
    worker_id text PRIMARY KEY,
    updated_at timestamptz NOT NULL DEFAULT now()
);
