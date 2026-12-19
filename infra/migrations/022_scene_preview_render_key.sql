-- Task 4.5 follow-up: record the render identity (template, params, inputs, adapter
-- version, scene hash) each preview was made with, so adapter upgrades refresh stills.
-- Existing rows have NULL and are re-rendered once on the next request.
ALTER TABLE scene_previews ADD COLUMN render_key sha256_hash;
