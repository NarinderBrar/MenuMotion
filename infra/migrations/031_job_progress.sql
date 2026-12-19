-- One-line live status a worker reports with its heartbeat (for example, which file the
-- parser is reading). Cleared on every new lease so a retry never shows stale text.
ALTER TABLE jobs ADD COLUMN progress text CHECK (progress IS NULL OR length(progress) <= 200);
