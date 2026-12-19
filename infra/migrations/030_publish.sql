-- Local publishing (plan 5.4, local slice): an approved candidate becomes an immutable,
-- numbered release served at /r/<slug>. One release per project is current; switching
-- is a single transaction, so a failed publish leaves the live release intact.
ALTER TABLE projects ADD COLUMN slug text UNIQUE
    CHECK (slug IS NULL OR slug ~ '^[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?$');
CREATE UNIQUE INDEX publication_releases_one_current
    ON publication_releases (project_id) WHERE is_current;
