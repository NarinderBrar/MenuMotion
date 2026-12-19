import test from "node:test";
import assert from "node:assert/strict";
import { hashFile, transferFile } from "../../app/pages/upload-transfer.ts";

class FakeXHR {
  static latest: FakeXHR;
  constructor() {
    FakeXHR.latest = this;
  }
  method = "";
  url = "";
  timeout = 0;
  status = 200;
  headers: Record<string, string> = {};
  body: Blob | undefined;
  upload = {
    onprogress: (_event: {
      lengthComputable: boolean;
      loaded: number;
      total: number;
    }) => {},
  };
  onload = () => {};
  onerror = () => {};
  ontimeout = () => {};
  onabort = () => {};
  open(method: string, url: string) {
    this.method = method;
    this.url = url;
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  send(body: Blob) {
    this.body = body;
  }
  abort() {
    this.onabort();
  }
}

test("hashing produces the declared SHA-256 fingerprint", async () => {
  assert.equal(
    await hashFile(new Blob(["abc"])),
    "sha256:ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
  );
});

test("raw PUT reports progress, times out and supports pause with the original messages", async (t) => {
  const descriptor = Object.getOwnPropertyDescriptor(
    globalThis,
    "XMLHttpRequest",
  );
  Object.defineProperty(globalThis, "XMLHttpRequest", {
    configurable: true,
    value: FakeXHR,
  });
  t.after(() => {
    if (descriptor)
      Object.defineProperty(globalThis, "XMLHttpRequest", descriptor);
    else Reflect.deleteProperty(globalThis, "XMLHttpRequest");
  });
  const file = new Blob(["abc"]);
  const progress: number[] = [];
  const transfer = transferFile(
    "https://upload.example/signed",
    file,
    (percent) => progress.push(percent),
  );
  const xhr = FakeXHR.latest;
  assert.equal(xhr.method, "PUT");
  assert.equal(xhr.url, "https://upload.example/signed");
  assert.equal(xhr.timeout, 10000);
  assert.deepEqual(xhr.headers, { "Content-Type": "application/octet-stream" });
  assert.equal(xhr.body, file);
  xhr.upload.onprogress({ lengthComputable: false, loaded: 1, total: 3 });
  xhr.upload.onprogress({ lengthComputable: true, loaded: 2, total: 3 });
  assert.deepEqual(progress, [67]);
  xhr.status = 204;
  xhr.onload();
  await transfer.done;

  for (const [event, message] of [
    ["onload", "File transfer failed. Retry to send the same file again."],
    ["onerror", "Transfer interrupted. Retry to send the same file again."],
    ["ontimeout", "Transfer interrupted. Retry to send the same file again."],
    ["onabort", "Transfer paused. Retry to send the same file again."],
  ] as const) {
    const failed = transferFile(
      "https://upload.example/signed",
      file,
      () => {},
    );
    FakeXHR.latest.status = 500;
    const rejected = assert.rejects(failed.done, { message });
    if (event === "onabort") failed.abort();
    else FakeXHR.latest[event]();
    await rejected;
  }
});
