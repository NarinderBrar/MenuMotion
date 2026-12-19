import assert from "node:assert/strict";
import test from "node:test";
import {
  issueText,
  issueWhere,
  uniqueIssues,
} from "../../workspace/issue-text.ts";

test("paths read as places people recognise, counted from 1", () => {
  assert.equal(
    issueWhere("lab/chapters/5/unsupported_request"),
    "Lab · chapter 6",
  );
  assert.equal(issueWhere("storyboard/scenes/0/visual"), "Video · scene 1");
  assert.equal(issueWhere("page/sections/2"), "Page · section 3");
  assert.equal(issueWhere(null), "");
});

test("known codes get plain wording; unknown ones keep the message", () => {
  const issue = {
    code: "unsupported_without_reason",
    severity: "error" as const,
    message: "A chapter without a chart requires an explanation.",
  };
  assert.match(issueText(issue), /no chart or animation yet/);
  assert.equal(
    issueText({ ...issue, code: "something_new", message: "Raw." }),
    "Raw.",
  );
});

test("the same check reported twice is shown once", () => {
  const issue = {
    code: "x",
    severity: "error" as const,
    message: "m",
    field_path: "lab/chapters/5",
  };
  assert.equal(uniqueIssues([issue, { ...issue }]).length, 1);
});
