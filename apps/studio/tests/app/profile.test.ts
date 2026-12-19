import test from "node:test";
import assert from "node:assert/strict";
import { ApiError } from "../../app/api.ts";
import {
  saveErrorMessage,
  validateReviewerName,
} from "../../app/pages/profile.ts";

test("validateReviewerName returns error for blank or spaces", () => {
  assert.equal(validateReviewerName(""), "Enter a reviewer name.");
  assert.equal(validateReviewerName("   "), "Enter a reviewer name.");
  assert.equal(validateReviewerName("\t\n"), "Enter a reviewer name.");
});

test("validateReviewerName returns null for a valid name", () => {
  assert.equal(validateReviewerName("Jane Doe"), null);
  assert.equal(validateReviewerName("  Jane Doe  "), null);
});

test("saveErrorMessage returns message for 422 ApiError", () => {
  const error = new ApiError(422, "Unprocessable entity");
  assert.equal(
    saveErrorMessage(error),
    "Enter a name of 1–120 characters without line breaks or control characters.",
  );
});

test("saveErrorMessage returns message for 500 ApiError", () => {
  const error = new ApiError(500, "Internal Server Error");
  assert.equal(
    saveErrorMessage(error),
    "Could not save your profile. Try again.",
  );
});

test("saveErrorMessage returns connection message for a plain Error and other values", () => {
  const plainError = new Error("Failed to fetch");
  assert.equal(
    saveErrorMessage(plainError),
    "Could not save your profile. Check your connection and try again.",
  );
  assert.equal(
    saveErrorMessage("Unknown error"),
    "Could not save your profile. Check your connection and try again.",
  );
  assert.equal(
    saveErrorMessage(null),
    "Could not save your profile. Check your connection and try again.",
  );
});
