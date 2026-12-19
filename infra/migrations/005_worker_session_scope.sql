-- A local owner grants a worker permission to claim only one project's pool.
ALTER TABLE worker_sessions ADD COLUMN project_id uuid REFERENCES projects(id) ON DELETE CASCADE;
