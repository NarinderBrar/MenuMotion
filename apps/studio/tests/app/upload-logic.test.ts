import test from "node:test";
import assert from "node:assert/strict";
import {
  validateFiles,
  fingerprint,
  errorMessage,
  progressPercent,
  uploadMessage,
  validateProjectId,
  reconcileResume,
  overallMessage,
  messages,
  storageKey,
  type UploadRecord,
} from "../../app/pages/upload-logic.ts";
import { ApiError } from "../../app/api.ts";

const preferences = {
  audience: "general",
  duration_seconds: 120,
  include_lab: true,
};
const id = "12345678-1234-1234-1234-123456789abc";
const project = { id, title: "Synthetic research demo", status: "created" };
const upload: UploadRecord = {
  id: "upload-1",
  filename: "demo.zip",
  declared_size: 12,
  declared_sha256: "sha256:abc",
  status: "complete",
  preferences,
};

test("file count and nonempty files, including exact boundaries", () => {
  assert.equal(validateFiles([]), messages.validation);
  assert.equal(validateFiles([{ name: "a", size: 0 }]), messages.validation);
  assert.equal(validateFiles([{ name: "a", size: -1 }]), messages.validation);
  assert.equal(validateFiles([{ name: "a", size: NaN }]), messages.validation);
  assert.equal(
    validateFiles([{ name: "a", size: Infinity }]),
    messages.validation,
  );
  assert.equal(validateFiles([{ name: "a", size: 1 }]), null);
  assert.equal(
    validateFiles(Array.from({ length: 200 }, () => ({ name: "a", size: 1 }))),
    null,
  );
  assert.equal(
    validateFiles(Array.from({ length: 201 }, () => ({ name: "a", size: 1 }))),
    messages.validation,
  );
});

test("250 MiB general and 50 MiB CSV size limits are inclusive", () => {
  const mib = 1024 * 1024;
  for (const name of ["a.zip", "a.pdf", "a.csv.txt"]) {
    assert.equal(validateFiles([{ name, size: 250 * mib }]), null);
    assert.equal(
      validateFiles([{ name, size: 250 * mib + 1 }]),
      messages.validation,
    );
  }
  for (const name of ["a.csv", "a.CSV", "a.CsV"]) {
    assert.equal(validateFiles([{ name, size: 50 * mib }]), null);
    assert.equal(
      validateFiles([{ name, size: 50 * mib + 1 }]),
      messages.validation,
    );
  }
  assert.equal(
    validateFiles([
      { name: "ok", size: 1 },
      { name: "bad.csv", size: 51 * mib },
    ]),
    messages.validation,
  );
});

test("fingerprints distinguish filename, size and content without delimiter collisions", () => {
  assert.equal(
    fingerprint('a".zip', 12, "sha256:abc"),
    JSON.stringify(['a".zip', 12, "sha256:abc"]),
  );
  for (const other of [
    fingerprint("b", 12, "sha256:abc"),
    fingerprint('a".zip', 13, "sha256:abc"),
    fingerprint('a".zip', 12, "sha256:def"),
  ]) {
    assert.notEqual(fingerprint('a".zip', 12, "sha256:abc"), other);
  }
});

test("API errors preserve string details and map structured details to the old message", () => {
  assert.equal(
    errorMessage(new ApiError(409, "Server detail")),
    "Server detail",
  );
  for (const detail of [{ message: "structured" }, [], null, 5]) {
    assert.equal(
      errorMessage(new ApiError(422, detail)),
      "The request failed. Check the file and try again.",
    );
  }
  assert.equal(errorMessage(new Error("Network error")), "Network error");
  for (const error of [null, undefined, {}, "failure", new Error("")]) {
    assert.equal(errorMessage(error), "Could not upload. Try again.");
    assert.equal(
      errorMessage(error, messages.projectFailed),
      "Could not create the project. Try again.",
    );
  }
});

test("each old error message remains unchanged through error mapping", () => {
  const errors = [
    "Choose 1–200 nonempty files within the size limits.",
    "Invalid project link.",
    "This project is unavailable for uploads.",
    "Resume this project's intake from the dashboard.",
    "File transfer failed. Retry to send the same file again.",
    "Transfer interrupted. Retry to send the same file again.",
    "Transfer paused. Retry to send the same file again.",
    "Could not upload. Try again.",
    "Could not create the project. Try again.",
    "The request failed. Check the file and try again.",
  ];
  for (const message of errors) {
    assert.ok(Object.values(messages).some((value) => value === message));
    assert.equal(errorMessage(new Error(message)), message);
    assert.equal(errorMessage(new ApiError(400, message)), message);
  }
});

test("progress rounds percentages and handles empty or out-of-range counts", () => {
  assert.equal(progressPercent(0, 100), 0);
  assert.equal(progressPercent(1, 3), 33);
  assert.equal(progressPercent(2, 3), 67);
  assert.equal(progressPercent(100, 100), 100);
  assert.equal(progressPercent(101, 100), 100);
  assert.equal(progressPercent(-1, 100), 0);
  assert.equal(progressPercent(1, 0), 0);
  assert.equal(progressPercent(1, -1), 0);
});

test("upload records map complete and pending statuses to exact messages", () => {
  assert.equal(uploadMessage(upload), "Verified and stored privately.");
  for (const status of ["registered", "uploading", "failed"]) {
    assert.equal(
      uploadMessage({ status }),
      "Reselect this original file to resume its upload.",
    );
  }
});

test("resume link validation matches the old link validation", () => {
  assert.equal(validateProjectId(id), null);
  assert.equal(validateProjectId(id.toUpperCase()), null);
  for (const value of ["", "123", `${id}/`, "g".repeat(36)]) {
    assert.equal(validateProjectId(value), "Invalid project link.");
  }
});

test("resume reconciles active entries and preferences, excluding failed uploads", () => {
  const pending = {
    ...upload,
    id: "upload-2",
    filename: "pending.csv",
    status: "registered",
  };
  const result = reconcileResume(
    project,
    [upload, pending, { ...upload, id: "failed", status: "failed" }],
    "session-key",
  );
  assert.deepEqual(result.uploads, [upload, pending]);
  assert.equal(
    result.message,
    "Project restored. Ingest verified files or reselect pending files to resume.",
  );
  assert.deepEqual(result.session, {
    version: 1,
    key: "session-key",
    project: id,
    title: project.title,
    preferences,
    entries: {
      [fingerprint(
        upload.filename,
        upload.declared_size,
        upload.declared_sha256,
      )]: { id: upload.id, preferences },
      [fingerprint(
        pending.filename,
        pending.declared_size,
        pending.declared_sha256,
      )]: { id: pending.id, preferences },
    },
  });
  assert.equal(storageKey, "menumotion-synthetic-upload-v1");
});

test("resume permits only active project statuses and handles no active uploads", () => {
  for (const status of ["created", "ingesting", "needs_input"]) {
    const result = reconcileResume(
      { ...project, status },
      [{ ...upload, status: "failed" }],
      "key",
    );
    assert.deepEqual(result.uploads, []);
    assert.deepEqual(result.session.entries, {});
    assert.equal(result.session.preferences, undefined);
    assert.equal(
      result.message,
      "Project restored. Choose your files to upload.",
    );
  }
  for (const status of ["complete", "archived", "failed", ""]) {
    assert.throws(() => reconcileResume({ ...project, status }, [], "key"), {
      message: "Resume this project's intake from the dashboard.",
    });
  }
});

test("overall status requires every selected file to be verified", () => {
  for (const rows of [
    [],
    [{ done: false }],
    [{ done: true }, { done: false }],
  ]) {
    assert.equal(overallMessage(rows), "Retry any interrupted files below.");
  }
  assert.equal(
    overallMessage([{ done: true }, { done: true }]),
    "All files verified. Ingest your files, then choose research video preferences. Put related files in one ZIP.",
  );
});
