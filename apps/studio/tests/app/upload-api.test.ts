import test from "node:test";
import assert from "node:assert/strict";
import { createWithKey } from "../../app/pages/upload-api.ts";
import { ApiError } from "../../app/api.ts";

test("creation retries retain the saved idempotency key after a lost response", async (t) => {
  const calls: RequestInit[] = [];
  t.mock.method(
    globalThis,
    "fetch",
    async (_url: string, init: RequestInit) => {
      calls.push(init);
      if (calls.length === 1) throw new TypeError("Lost response");
      return Response.json({ id: "project-1" });
    },
  );
  const body = { title: "Synthetic research demo" };
  await assert.rejects(
    createWithKey("/v1/synthetic-projects", body, "saved-key"),
    /Lost response/,
  );
  assert.deepEqual(
    await createWithKey("/v1/synthetic-projects", body, "saved-key"),
    { id: "project-1" },
  );
  assert.equal(calls.length, 2);
  for (const call of calls) {
    assert.equal(call.method, "POST");
    assert.equal(call.body, JSON.stringify(body));
    assert.deepEqual(call.headers, {
      "Content-Type": "application/json",
      "X-MenuMotion-Local-Request": "1",
      "Idempotency-Key": "saved-key",
    });
  }
});

test("creation failures use the shared ApiError contract", async (t) => {
  t.mock.method(globalThis, "fetch", async () =>
    Response.json({ detail: "Project unavailable" }, { status: 409 }),
  );
  await assert.rejects(
    createWithKey("/v1/synthetic-projects", {}, "saved-key"),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 409);
      assert.equal(error.detail, "Project unavailable");
      return true;
    },
  );
});
