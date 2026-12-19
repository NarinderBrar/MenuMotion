import assert from "node:assert/strict";
import { test } from "node:test";
import { clipAt, currentPreviews } from "../workspace/scene-previews.ts";
import type {
  Clip,
  Previews,
  SceneOutcome,
} from "../workspace/scene-previews.ts";
import { newScene } from "../workspace/logic.ts";

const clips: Clip[] = [
  {
    scene_id: "a",
    content_hash: "a",
    start_s: 0,
    end_s: 2.5,
    duration_s: 2.5,
    artifact_url: "a.png",
    status: "rendered",
    narration: "First",
  },
  {
    scene_id: "b",
    content_hash: "b",
    start_s: 2.5,
    end_s: 6,
    duration_s: 3.5,
    artifact_url: "b.png",
    status: "rendered",
    narration: "Second",
  },
];
test("animatic holds scenes for their exact interval, with exclusive end boundaries", () => {
  assert.equal(clipAt(clips, 0)?.scene_id, "a");
  assert.equal(clipAt(clips, 2.499)?.scene_id, "a");
  assert.equal(clipAt(clips, 2.5)?.scene_id, "b");
  assert.equal(clipAt(clips, 6)?.scene_id, "b");
  assert.equal(clipAt([], 0), undefined);
});
test("a saved edit invalidates only that scene while the debounce is pending", () => {
  const scenes: [ReturnType<typeof newScene>, ReturnType<typeof newScene>] = [
    newScene("a"),
    newScene("b"),
  ];
  scenes[0].content_hash = "sha256:new";
  scenes[1].content_hash = "sha256:b";
  const data: Previews = {
    previews: [
      {
        scene_id: "a",
        content_hash: "sha256:old",
        artifact_url: "old.png",
        status: "rendered",
        evidence_label: "illustration",
        reason: null,
      },
      {
        scene_id: "b",
        content_hash: "sha256:b",
        artifact_url: "b.png",
        status: "rendered",
        evidence_label: "illustration",
        reason: null,
      },
    ],
    timeline: { duration_s: 6, clips },
  };
  const current = currentPreviews(data, scenes);
  assert.equal(current.previews[0]?.artifact_url, null);
  assert.equal(current.previews[1]?.artifact_url, "b.png");
  assert.equal(current.timeline.clips[0]?.artifact_url, null);
  assert.equal(current.timeline.clips[1]?.artifact_url, "b.png");
});

const failedOutcome: SceneOutcome = {
  status: "not_generated",
  label: "Requested animation unavailable",
  message: "Blender Cycles requested; retained source image is a fallback.",
  render_blocked: true,
  alternative_available: true,
  alternative_selected: false,
  requested_renderer: "blender_cycles",
  generated_adapter: "blender_code",
  selected_adapter: "manim",
  selected_template: "figure_callout@1",
  selected_candidate: null,
  static_status: "rejected",
  generation_render_status: "unknown",
  qa_status: "unavailable",
};

function selectedData(outcome: SceneOutcome) {
  const scene = newScene("a");
  scene.content_hash = "sha256:selected";
  const data: Previews = {
    previews: [
      {
        scene_id: scene.id,
        content_hash: scene.content_hash,
        artifact_url: "selected.png",
        video_url: "selected.mp4",
        status: "rendered",
        reason: null,
        evidence_label: "illustration",
        outcome,
      },
    ],
    timeline: { duration_s: 0, clips: [] },
  };
  return { scene, data };
}

test("blocked requested output hides cached fallback pixels in cards and playback", () => {
  const { scene, data } = selectedData(failedOutcome);
  const current = currentPreviews(data, [scene]);
  for (const preview of [...current.previews, ...current.timeline.clips]) {
    assert.equal(preview.artifact_url, null);
    assert.equal(preview.video_url, null);
    assert.equal(preview.status, "not_generated");
    assert.equal(preview.outcome?.static_status, "rejected");
  }
});

test("advisory QA and explicit alternative selection retain the same selected media", () => {
  for (const status of ["needs_review", "alternative"]) {
    const { scene, data } = selectedData({
      ...failedOutcome,
      status,
      render_blocked: false,
      alternative_selected: status === "alternative",
      qa_status: "needs_review",
    });
    const current = currentPreviews(data, [scene]);
    assert.equal(current.previews[0]?.video_url, "selected.mp4");
    assert.equal(current.timeline.clips[0]?.video_url, "selected.mp4");
    assert.equal(current.timeline.clips[0]?.outcome?.qa_status, "needs_review");
    scene.content_hash = "sha256:edited";
    const stale = currentPreviews(data, [scene]);
    assert.equal(stale.timeline.clips[0]?.video_url, null);
    assert.equal(stale.timeline.clips[0]?.outcome, undefined);
  }
});
