import test from "node:test";
import assert from "node:assert/strict";
import { paths, projectRoutes } from "../../app/routes.ts";

test("project paths encode the id", () => {
  assert.equal(paths.project("a/b"), "/projects/a%2Fb");
  assert.equal(paths.check("a/b"), "/projects/a%2Fb/check");
  assert.equal(paths.projects, "/");
  assert.equal(paths.profile, "/profile");
});

test("all project screens use the canonical path convention", () => {
  assert.equal(paths.storyboard("a/b"), "/projects/a%2Fb/storyboard");
  assert.equal(
    paths.storyboard("a/b", "scene & 2"),
    "/projects/a%2Fb/storyboard?scene=scene+%26+2",
  );
  assert.equal(paths.render("a/b"), "/projects/a%2Fb/render");
  assert.equal(paths.review("a/b"), "/projects/a%2Fb/review");
  assert.equal(paths.preferences("a/b"), "/projects/a%2Fb/preferences");
  assert.deepEqual(Object.values(projectRoutes), [
    "/projects/:projectId/preferences",
    "/projects/:projectId/check",
    "/projects/:projectId/storyboard",
    "/projects/:projectId/render",
    "/projects/:projectId/review",
  ]);
});
