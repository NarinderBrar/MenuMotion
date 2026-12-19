import assert from "node:assert/strict";
import { test } from "node:test";
import type { ChapterThumbnail } from "../workspace/lab-thumbnails.ts";
import {
  alternativeChapter,
  applyPreviewEvent,
  projectIdFromUrl,
  statusText,
  thumbnailUrl,
} from "../workspace/lab-thumbnails.ts";
import {
  parseProjectEvent,
  subscribeProjectEvents,
} from "../workspace/project-events.ts";

const hash = (c: string) => `sha256:${c.repeat(64)}`;
const artifact = "0f8fad5b-d9cb-469f-a165-70867728950e";
const project = "6ba7b810-9dad-11d1-80b4-00c04fd430c8";
const states = (): ChapterThumbnail[] => [
  {
    chapter_id: "one",
    title: "One",
    evidence_label: "recorded_data",
    content_hash: hash("a"),
    artifact_id: null,
    status: "pending",
  },
  {
    chapter_id: "two",
    title: "Two",
    evidence_label: "recorded_data",
    content_hash: hash("b"),
    artifact_id: null,
    status: "unsupported",
    reason: "Needs a simulator.",
    alternative: "a data explorer chart",
  },
];
const event = (payload: Record<string, unknown>) => ({
  id: "1",
  type: "lab_chapter_preview_ready",
  payload,
  created_at: "",
});

test("a rendered event updates only the chapter with the same content hash", () => {
  const next = applyPreviewEvent(
    states(),
    event({
      chapter_id: "one",
      content_hash: hash("a"),
      artifact_id: artifact,
      status: "rendered",
    }),
  );
  assert.equal(next[0]?.status, "rendered");
  assert.equal(next[0]?.artifact_id, artifact);
  assert.deepEqual(next[1], states()[1]);
});

test("stale, malformed and foreign events are ignored", () => {
  const base = states();
  for (const payload of [
    {
      chapter_id: "one",
      content_hash: hash("c"),
      artifact_id: artifact,
      status: "rendered",
    },
    {
      chapter_id: "one",
      content_hash: hash("a"),
      artifact_id: "x",
      status: "rendered",
    },
    {
      chapter_id: "one",
      content_hash: "nope",
      artifact_id: artifact,
      status: "rendered",
    },
    {
      chapter_id: "one",
      content_hash: hash("a"),
      artifact_id: artifact,
      status: "evil",
    },
  ])
    assert.equal(applyPreviewEvent(base, event(payload)), base);
  assert.equal(
    applyPreviewEvent(base, { ...event({}), type: "scene_preview_ready" }),
    base,
  );
});

test("unsupported placeholders link to a chapter that has a chart", () => {
  assert.equal(alternativeChapter(states(), "two"), "one");
  assert.equal(alternativeChapter([states()[1]!], "two"), null);
  assert.equal(statusText(states()[1]!), "Needs a simulator.");
  assert.equal(statusText(states()[0]!), "Rendering thumbnail…");
});

test("urls are project scoped", () => {
  assert.equal(projectIdFromUrl(`/v1/projects/${project}`), project);
  assert.equal(projectIdFromUrl("/v1/projects/../x"), null);
  assert.equal(
    thumbnailUrl(`/v1/projects/${project}`, artifact),
    `/v1/projects/${project}/lab-previews/${artifact}/image`,
  );
});

test("project events are parsed strictly and filtered by type", () => {
  assert.equal(parseProjectEvent("not json"), null);
  assert.equal(parseProjectEvent('{"id":"1","type":"x","payload":[]}'), null);
  const listeners: ((message: { data: string }) => void)[] = [];
  let url = "";
  let closed = false;
  const received: string[] = [];
  const stop = subscribeProjectEvents(
    project,
    ["lab_chapter_preview_ready"],
    (item) => received.push(item.id),
    "7",
    (target) => {
      url = target;
      return {
        addEventListener: (_: string, listener: unknown) =>
          listeners.push(listener as (message: { data: string }) => void),
        close: () => {
          closed = true;
        },
      } as unknown as EventSource;
    },
  );
  assert.equal(url, `/v1/projects/${project}/events/stream?after=7`);
  for (const [id, type] of [
    ["8", "revision.created"],
    ["9", "lab_chapter_preview_ready"],
  ])
    listeners[0]!({
      data: JSON.stringify({ id, type, payload: {}, created_at: "" }),
    });
  assert.deepEqual(received, ["9"]);
  stop();
  assert.ok(closed);
});
