-- Local MVP (owner, 2026-11-12): besides synthetic fixtures, a project may hold a
-- paper that is already published. Unpublished work stays refused until D3/D6
-- deployment terms apply. The two classes exclude each other and never change.
ALTER TABLE projects ADD COLUMN is_published boolean NOT NULL DEFAULT false;
ALTER TABLE projects ADD CONSTRAINT projects_single_input_class
    CHECK (NOT (is_fixture AND is_published));

CREATE FUNCTION published_classification_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.is_published IS DISTINCT FROM OLD.is_published THEN
        RAISE EXCEPTION 'Published-paper classification is immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER published_classification BEFORE UPDATE ON projects
    FOR EACH ROW EXECUTE FUNCTION published_classification_guard();
