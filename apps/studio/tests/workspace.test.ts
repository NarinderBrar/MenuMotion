import assert from "node:assert/strict";
import { test } from "node:test";
import {
  ApiError,
  blockingIssues,
  buildPatch,
  conflictFrom,
  DraftEditor,
  newScene,
  reorder,
  request,
  retime,
} from "../workspace/logic.ts";
import { sceneFigures } from "../workspace/scene-figures.ts";
import { sketchPlaceholder } from "../workspace/scene-previews.ts";
import type { FigureProposal } from "../../../packages/spec-types/src/generated.ts";
import type {
  Draft,
  Issue,
  Plan,
  ProjectSpec,
  SceneSpec,
} from "../workspace/logic.ts";

const scene = (id: string, start: number, end: number): SceneSpec => ({
  id,
  title: id,
  evidence_label: "illustration",
  narration: { start, end, source: "script", text: "Original" },
  visual: { adapter: "compositor", template: "title", params: { count: 3 } },
  sources: [],
});

test("preview failures and missing sketches do not show an endless loading state", () => {
  for (const status of [
    "failed",
    "timed_out",
    "cancelled",
    "unsupported",
    "missing",
    "rendered",
  ])
    assert.equal(sketchPlaceholder({ status, reason: null }).pending, false);
  assert.equal(
    sketchPlaceholder({ status: "queued", reason: null }).pending,
    true,
  );
  assert.equal(
    sketchPlaceholder({ status: "failed", reason: "Equation failed to render" })
      .message,
    "Equation failed to render",
  );
});
function fixture(): Draft {
  const document: ProjectSpec = {
    project_id: "aabbccdd-1234-1234-1234-123456789abc",
    revision: 1,
    brief: {
      problem: "Question",
      method: "Method",
      findings: [],
      limitations: [],
      unresolved_questions: [],
    },
    evidence: { items: [] },
    storyboard: { scenes: [scene("one", 0, 3), scene("two", 3, 8)] },
    lab: null,
    page: {
      title: "Example",
      authors: [{ name: "Author" }],
      citations: [],
      licenses: [],
      public_files: [],
      status: "synthetic_fixture",
      sections: [],
    },
  };
  return {
    version: 0,
    base_revision: 1,
    current_revision: 1,
    document,
    dirty: false,
    stale: false,
  };
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

test("reordering preserves durations, evidence and numeric parameters, then retimes contiguously", () => {
  const original = fixture().document.storyboard.scenes;
  const result = reorder(original, 0, 1);
  assert.deepEqual(
    result.map((item) => [item.id, item.narration.start, item.narration.end]),
    [
      ["two", 0, 5],
      ["one", 5, 8],
    ],
  );
  assert.equal(result[1]?.visual?.params?.count, 3);
  assert.equal(original[0].narration.end, 3);
  assert.throws(() => reorder(original, -1, 0));
  assert.throws(() => retime([]));
  assert.throws(() => retime([scene("invalid", 0, 0)]));
});

test("duration changes, additions and deletions produce a contiguous timeline", () => {
  const original = fixture().document.storyboard.scenes;
  const updated = retime([
    { ...original[0], narration: { ...original[0].narration, end: 7 } },
    original[1]!,
    scene("new", 0, 2),
  ]);
  assert.deepEqual(
    updated.map((item) => [item.narration.start, item.narration.end]),
    [
      [0, 7],
      [7, 12],
      [12, 14],
    ],
  );
  assert.deepEqual(
    retime(updated.slice(1)).map((item) => [
      item.narration.start,
      item.narration.end,
    ]),
    [
      [0, 5],
      [5, 7],
    ],
  );
});

test("patches contain only changed editable top-level fields and preserve arrays", () => {
  const original = fixture().document;
  assert.deepEqual(buildPatch(original, original), {});
  const next = {
    ...original,
    revision: 99,
    page: { ...original.page, title: "Edited" },
  };
  assert.deepEqual(buildPatch(original, next), { page: next.page });
  assert.deepEqual(
    buildPatch(original, {
      ...original,
      storyboard: { scenes: reorder(original.storyboard.scenes, 0, 1) },
    }).storyboard?.scenes.map((item) => item.id),
    ["two", "one"],
  );
});

test("blocking issues include plan, project, scene, chapter and evidence errors only", () => {
  const make = (code: string, severity: Issue["severity"]): Issue => ({
    code,
    severity,
    message: code,
  });
  const document = fixture().document;
  document.storyboard.scenes[0].unresolved = [
    make("scene", "critical"),
    make("warn", "warning"),
  ];
  document.evidence.unresolved = [make("evidence", "error")];
  document.lab = {
    assumptions: [],
    chapters: [
      {
        id: "chapter",
        title: "Chapter",
        chart: null,
        evidence_label: "illustration",
        preset: {},
        sources: [],
        takeaway: "Result",
        viewer_goal: "Explore",
        visible_controls: [],
        unresolved: [make("chapter", "error")],
      },
    ],
    charts: [],
    evidence_label: "illustration",
    mode: "data_explorer",
    model_version: null,
    params: [],
    reference_cases: [],
    seed: 1,
    template: "lab",
  };
  const plan: Plan = {
    plan_run_id: "run",
    revision: 1,
    approved: false,
    blocking: true,
    issues: [make("plan", "error")],
    project_issues: [make("project", "critical"), make("plan", "error")],
    key_topics: [],
    simulation: { supported: false, missing_requirements: [] },
    created_at: "now",
    prompt_version: "v1",
    catalog_digest: "digest",
  };
  assert.deepEqual(
    blockingIssues(document, plan).map((item) => item.code),
    ["plan", "project", "evidence", "scene", "chapter"],
  );
});

test("saves serialize concurrent edits and use the version from each server response", async () => {
  const initial = fixture();
  const first = deferred<Draft>();
  const bodies: {
    expected_version: number;
    patch: { page?: ProjectSpec["page"] };
  }[] = [];
  const editor = new DraftEditor(
    "/v1/projects/id",
    initial,
    () => {},
    async <T>(_url: string, _method?: string, body?: unknown) => {
      const payload = body as (typeof bodies)[number];
      bodies.push(payload);
      if (bodies.length === 1) return (await first.promise) as T;
      return {
        ...initial,
        version: 2,
        document: { ...initial.document, ...payload.patch },
      } as T;
    },
  );
  try {
    editor.edit({
      ...initial.document,
      page: { ...initial.document.page, title: "First" },
    });
    const saving = editor.save();
    editor.edit({
      ...editor.state.document,
      page: { ...editor.state.document.page, title: "Second" },
    });
    const alsoSaving = editor.save();
    assert.equal(bodies.length, 1);
    first.resolve({
      ...initial,
      version: 1,
      document: {
        ...initial.document,
        page: {
          ...initial.document.page,
          title: "First",
          content_hash: "server-hash",
        },
      },
    });
    await Promise.all([saving, alsoSaving]);
    assert.deepEqual(
      bodies.map((item) => item.expected_version),
      [0, 1],
    );
    assert.equal(editor.state.document.page.title, "Second");
    assert.equal(editor.state.status, "saved");
  } finally {
    editor.dispose();
  }
});

test("409 pauses autosave, retains local text and diff, and requires explicit load latest", async () => {
  const initial = fixture();
  const latest = {
    ...initial,
    version: 9,
    document: {
      ...initial.document,
      page: { ...initial.document.page, title: "Server edit" },
    },
  };
  const diff = {
    changes: [{ path: "/page/title", before: "Example", after: "Server edit" }],
  };
  const calls: string[] = [];
  const editor = new DraftEditor(
    "/v1/projects/id",
    initial,
    () => {},
    async <T>(_url: string, method = "GET") => {
      calls.push(method);
      if (method === "PATCH")
        throw new ApiError(409, {
          code: "stale_draft",
          message: "Someone edited this draft",
          current: latest,
          diff,
        });
      return latest as T;
    },
  );
  try {
    editor.edit({
      ...initial.document,
      page: { ...initial.document.page, title: "Local edit" },
    });
    await editor.save();
    assert.equal(editor.state.status, "conflict");
    assert.equal(editor.state.document.page.title, "Local edit");
    assert.deepEqual(editor.state.conflict?.diff, diff);
    await editor.save();
    editor.edit(initial.document);
    assert.deepEqual(calls, ["PATCH"]);
    await editor.loadLatest();
    assert.equal(editor.state.document.page.title, "Server edit");
    assert.equal(editor.state.draft.version, 9);
    assert.equal(editor.state.status, "saved");
  } finally {
    editor.dispose();
  }
});

test("non-stale 409s and unavailable diffs still block instead of overwriting", () => {
  assert.equal(
    conflictFrom(new ApiError(409, "Idempotency conflict"))?.diff,
    null,
  );
  assert.equal(conflictFrom(new ApiError(422, "Invalid draft")), null);
});

test("failed saves retain edits for explicit retry; freeze first drains pending edits", async () => {
  const initial = fixture();
  const methods: string[] = [];
  let fail = true;
  let saved = initial;
  const editor = new DraftEditor(
    "/v1/projects/id",
    initial,
    () => {},
    async <T>(_url: string, method = "GET", body?: unknown) => {
      methods.push(method);
      if (method === "PATCH") {
        if (fail) {
          fail = false;
          throw new Error("Offline");
        }
        const patch = (body as { patch: Partial<ProjectSpec> }).patch;
        saved = {
          ...initial,
          version: 1,
          document: { ...initial.document, ...patch },
        };
        return saved as T;
      }
      if (method === "POST") {
        assert.deepEqual(body, { base_revision: 1, expected_version: 1 });
        saved = { ...saved, version: 2, base_revision: 2, current_revision: 2 };
        return { revision: 2, draft_version: 2, created: true } as T;
      }
      return saved as T;
    },
  );
  try {
    editor.edit({
      ...initial.document,
      page: { ...initial.document.page, title: "Edit" },
    });
    await editor.save();
    assert.equal(editor.state.status, "error");
    assert.equal(editor.state.document.page.title, "Edit");
    await editor.freeze();
    assert.deepEqual(methods, ["PATCH", "PATCH", "POST", "GET"]);
    assert.equal(editor.state.draft.base_revision, 2);
  } finally {
    editor.dispose();
  }
});

test("plan contract allows 404 and request boundary headers protect all mutations", async () => {
  const original = globalThis.fetch;
  const calls: { url: string; init: RequestInit | undefined }[] = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return new Response(
      JSON.stringify(
        String(url).endsWith("/plan") ? { detail: "No plan" } : fixture(),
      ),
      { status: String(url).endsWith("/plan") ? 404 : 200 },
    );
  };
  try {
    await assert.rejects(
      request<Plan>("/v1/projects/id/plan"),
      (error: unknown) => error instanceof ApiError && error.status === 404,
    );
    await request("/v1/projects/id/draft", "PATCH", { expected_version: 0 });
    await request("/v1/projects/id/revisions", "POST", { expected_version: 1 });
    for (const call of calls.slice(1)) {
      const headers = call.init?.headers as Record<string, string>;
      assert.equal(headers["X-MenuMotion-Local-Request"], "1");
      assert.match(headers["Idempotency-Key"]!, /^[\w-]{8,128}$/);
    }
    assert.notEqual(
      (calls[1]?.init?.headers as Record<string, string>)["Idempotency-Key"],
      (calls[2]?.init?.headers as Record<string, string>)["Idempotency-Key"],
    );
    assert.ok(calls.every((call) => !/llm|planner/.test(call.url)));
  } finally {
    globalThis.fetch = original;
  }
});

test("new scenes retain a blocking issue until a supported visual is supplied", () => {
  const added = newScene("scene-new");
  assert.equal(added.visual, null);
  assert.equal(added.evidence_label, "illustration");
  assert.equal(added.unresolved?.[0]?.severity, "error");
  const document = fixture().document;
  document.storyboard.scenes.push(added);
  assert.equal(blockingIssues(document, null)[0]?.code, "unsupported_visual");
});

test("autosave debounces to 800 ms and cancels on dispose", async (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const initial = fixture();
  let calls = 0;
  const editor = new DraftEditor(
    "/v1/projects/id",
    initial,
    () => {},
    async <T>() => {
      calls++;
      return initial as T;
    },
  );
  editor.edit({
    ...initial.document,
    page: { ...initial.document.page, title: "First" },
  });
  context.mock.timers.tick(799);
  assert.equal(calls, 0);
  editor.edit({
    ...initial.document,
    page: { ...initial.document.page, title: "Second" },
  });
  context.mock.timers.tick(799);
  assert.equal(calls, 0);
  editor.dispose();
  context.mock.timers.tick(1);
  assert.equal(calls, 0);
});

test("autosave fires after 800 ms without an explicit save", async (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const initial = fixture();
  let calls = 0;
  const editor = new DraftEditor(
    "/v1/projects/id",
    initial,
    () => {},
    async <T>(_url: string, _method?: string, body?: unknown) => {
      calls++;
      return {
        ...initial,
        version: 1,
        document: {
          ...initial.document,
          ...(body as { patch: Partial<ProjectSpec> }).patch,
        },
      } as T;
    },
  );
  try {
    editor.edit({
      ...initial.document,
      page: { ...initial.document.page, title: "Autosaved" },
    });
    context.mock.timers.tick(800);
    await editor.running;
    assert.equal(calls, 1);
    assert.equal(editor.state.status, "saved");
  } finally {
    editor.dispose();
  }
});

test("loading a still-stale draft keeps editing blocked", async () => {
  const initial = { ...fixture(), stale: true };
  const editor = new DraftEditor(
    "/v1/projects/id",
    initial,
    () => {},
    async <T>() => initial as T,
  );
  try {
    await editor.loadLatest();
    assert.equal(editor.state.status, "conflict");
    editor.edit({
      ...initial.document,
      page: { ...initial.document.page, title: "Blocked" },
    });
    assert.equal(editor.state.document.page.title, initial.document.page.title);
  } finally {
    editor.dispose();
  }
});

test("freeze read failure exits the busy state and retains local work", async () => {
  const initial = fixture();
  const editor = new DraftEditor(
    "/v1/projects/id",
    initial,
    () => {},
    async <T>(_url: string, method = "GET") => {
      if (method === "GET") throw new Error("Read failed");
      return { revision: 1, created: false } as T;
    },
  );
  try {
    await editor.freeze();
    assert.equal(editor.state.status, "error");
    assert.equal(editor.state.error, "Read failed");
    assert.equal(editor.state.document, initial.document);
  } finally {
    editor.dispose();
  }
});

test("motion sketch samples actions at 5 FPS and clamps each track", async () => {
  const { sketchTime, sketchObjects, sketchBeat, findSketch } = await import(
    "../workspace/motion-sketch.ts"
  );
  const sketch = {
    description: "A particle travels into a tube.",
    objects: [
      {
        id: "particle",
        shape: "circle" as const,
        label: "Particle",
        x: 10,
        y: 50,
        width: 5,
        height: 5,
      },
    ],
    tracks: [
      {
        target: "particle",
        property: "x" as const,
        keys: [
          { at: 0, value: 10 },
          { at: 1, value: 90 },
        ],
      },
    ],
    beats: [
      { at: 0, text: "Approach" },
      { at: 0.5, text: "Capture" },
    ],
  };
  assert.equal(sketchTime(0.19, 10), 0);
  assert.equal(sketchTime(0.2, 10), 0.02);
  assert.equal(sketchObjects(sketch, 0.5)[0]?.x, 50);
  assert.equal(sketchObjects(sketch, -1)[0]?.x, 10);
  assert.equal(sketchObjects(sketch, 2)[0]?.x, 90);
  assert.equal(sketchBeat(sketch, 0.49), "Approach");
  assert.equal(sketchBeat(sketch, 0.5), "Capture");
  const bound = [{ scene_id: "one", scene_hash: "saved-hash", sketch }];
  assert.equal(findSketch(bound, "one", "edited-hash"), undefined);
  assert.equal(findSketch(bound, "one", null), undefined);
  assert.equal(findSketch(bound, "one", "saved-hash"), sketch);
});

test("scenes show each figure's Check Inputs treatment and whether it is honoured", () => {
  const anchor = {
    kind: "page" as const,
    artifact_hash: "sha256:" + "a".repeat(64),
    page: 3,
    quote: "Fig 1.",
  };
  const proposal = (
    figure_id: string,
    requested_treatment: FigureProposal["requested_treatment"],
    readiness: FigureProposal["readiness"],
    scene_id?: string,
  ): FigureProposal =>
    ({
      figure_id,
      requested_treatment,
      proposed_treatment: requested_treatment,
      readiness,
      missing_inputs:
        readiness === "ready_for_review" ? [] : ["Needs image analysis."],
      production: scene_id ? [{ scene_id }] : [],
      source: anchor,
    }) as unknown as FigureProposal;
  const shown = {
    ...scene("s1", 0, 4),
    sources: [{ evidence_id: "fig-cited", anchor }],
  } as SceneSpec;
  const figures = sceneFigures(
    shown,
    [
      proposal("fig-bound", "animate", "ready_for_review", "s1"),
      proposal("fig-cited", "animate", "missing_input"),
      proposal("fig-other", "original", "ready_for_review", "s2"),
    ],
    { "fig-bound": "/v1/projects/p/figures/a" },
  );
  assert.deepEqual(
    figures.map((f) => [f.figureId, f.badge, f.tone, f.imageUrl, f.missing]),
    [
      ["fig-bound", "Recreated", "good", "/v1/projects/p/figures/a", []],
      [
        "fig-cited",
        "Recreation needs input",
        "warn",
        null,
        ["Needs image analysis."],
      ],
    ],
  );
  const original = sceneFigures(
    { ...scene("s2", 0, 4), sources: [] } as SceneSpec,
    [proposal("fig-other", "animate_original", "ready_for_review", "s2")],
  );
  assert.equal(original[0]?.badge, "Original + guided motion");
  const comparison = sceneFigures(
    {
      ...shown,
      generation: { route: "fallback", attempts: 0 },
      visual: {
        adapter: "manim",
        template: "image_compare@1",
        params: {
          figure_id: "fig-bound",
          comparison_id: "fig-cited",
          focus: { region: [0.1, 0.1, 0.8, 0.8] },
        },
      },
    } as SceneSpec,
    [
      proposal("fig-bound", "animate", "ready_for_review", "s1"),
      proposal("fig-cited", "animate", "ready_for_review", "s1"),
    ],
  );
  assert.deepEqual(
    comparison.map((figure) => figure.badge),
    ["Recreation fell back to original", "Recreation fell back to original"],
  );
});
