import {
  useEffect,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { Link } from "react-router";
import type {
  CodeScene,
  FigureProposal,
  SceneSpec,
} from "../../../../packages/spec-types/src/generated.ts";
import { paths } from "../../app/routes.ts";
import { sceneFigures } from "../scene-figures.ts";
import { request, type DraftEditor, type EditorState } from "../logic.ts";
import { AnimaticPlayer, ScenePreview } from "../ScenePreview.tsx";
import { AttachResults } from "../AttachResults.tsx";
import { VoicePanel } from "../VoicePanel.tsx";
import { StyleEditor } from "./StyleEditor.tsx";
import { STYLE_LABELS, styleOf } from "../scene-style.ts";
import type { BoundSketch } from "../motion-sketch.ts";
import { findSketch } from "../motion-sketch.ts";
import { MotionSketch } from "../MotionSketch.tsx";
import {
  Badge,
  Duration,
  Issues,
  JsonParameter,
  TextField,
} from "./FormControls.tsx";
import { useChangeBatches } from "../ChangeBatchesContext.tsx";
import { LiveStatus } from "./LiveStatus.tsx";
import { ProgressTimeline } from "./ProgressTimeline.tsx";
import "./scene-inspector.css";
import "./source-review.css";

type Preview = ComponentProps<typeof ScenePreview>["preview"];
type AnimaticData = ComponentProps<typeof AnimaticPlayer>["data"];
type AnimaticError = ComponentProps<typeof AnimaticPlayer>["error"];

export function VideoItems({
  scenes,
  scene,
  locked,
  previewFor,
  onSelect,
  onMove,
  onDelete,
  onAdd,
  sketches,
  figureProposals = [],
}: {
  scenes: SceneSpec[];
  scene: SceneSpec;
  locked: boolean;
  previewFor: (sceneId: string) => Preview;
  onSelect: (id: string) => void;
  onMove: (from: number, to: number) => void;
  onDelete: (id: string) => void;
  onAdd: () => void;
  sketches: BoundSketch[];
  figureProposals?: readonly FigureProposal[];
}) {
  const { getSceneStatus, detailed } = useChangeBatches();
  const selectedSketch = findSketch(sketches, scene.id, scene.content_hash);
  return (
    <>
      <ol className="scene-list">
        {scenes.map((item, index) => {
          const sketch = detailed
            ? undefined
            : findSketch(sketches, item.id, item.content_hash);
          const status = getSceneStatus(item.id);
          return (
            <li
              key={item.id}
              data-scene-id={item.id}
              className={`${item.id === scene.id ? "selected" : ""} ${status.isRegenerating ? "scene-regenerating" : ""}`}
              draggable={!locked}
              onDragStart={(event) => {
                event.dataTransfer.setData("text/plain", item.id);
                event.dataTransfer.effectAllowed = "move";
              }}
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => {
                event.preventDefault();
                const from = scenes.findIndex(
                  (candidate) =>
                    candidate.id === event.dataTransfer.getData("text/plain"),
                );
                if (!locked && from >= 0 && from !== index) onMove(from, index);
              }}
            >
              <button
                className="item-select"
                aria-pressed={item.id === scene.id}
                aria-label={`${String(index + 1).padStart(2, "0")} · ${item.title}`}
                onClick={() => onSelect(item.id)}
                onKeyDown={(event) => {
                  if (
                    event.altKey &&
                    (event.key === "ArrowUp" || event.key === "ArrowDown")
                  ) {
                    event.preventDefault();
                    const to = index + (event.key === "ArrowUp" ? -1 : 1);
                    if (!locked && to >= 0 && to < scenes.length)
                      onMove(index, to);
                  }
                }}
              >
                <span className="storyboard-thumbnail">
                  {notGenerated(item, previewFor(item.id)) ? (
                    <span className="sketch-loading-hint not-generated">
                      Not generated yet
                    </span>
                  ) : previewFor(item.id)?.artifact_url ? (
                    <img
                      src={previewFor(item.id)?.artifact_url ?? ""}
                      alt={`Select shot ${index + 1}: ${item.title}`}
                    />
                  ) : sketch ? (
                    <MotionSketch
                      sketch={sketch}
                      seconds={(item.narration.end - item.narration.start) / 2}
                      duration={item.narration.end - item.narration.start}
                      compact
                      figures={
                        sketches.find(
                          (bound) =>
                            bound.scene_id === item.id &&
                            bound.scene_hash === item.content_hash,
                        )?.figures
                      }
                    />
                  ) : (
                    <span className="sketch-loading-hint">
                      {previewFor(item.id)?.reason ??
                        (detailed ? "Preparing preview…" : "Preparing sketch…")}
                    </span>
                  )}
                </span>
                <div className="scene-card-info">
                  <div className="scene-card-headline">
                    <span className="scene-index-num">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <span className="scene-title-text">{item.title}</span>
                  </div>
                  <div className="scene-card-subline">
                    {status.isRegenerating ? (
                      <span className="figure-treatment-badge active-regen">
                        ⏳ Regenerating…
                      </span>
                    ) : status.isReady ? (
                      <span className="figure-treatment-badge ready-regen">
                        ✦ Review proposal
                      </span>
                    ) : status.isStaged ? (
                      <span className="figure-treatment-badge staged-regen">
                        ⚡ Staged
                      </span>
                    ) : null}
                    {item.unresolved?.length ? (
                      <span className="scene-issue-pill">· Issues</span>
                    ) : null}
                    {(item.generation || previewFor(item.id)?.outcome) && (
                      <span
                        className="figure-treatment-badge neutral"
                        title={
                          previewFor(item.id)?.outcome?.message ??
                          item.generation?.reason
                        }
                      >
                        {previewFor(item.id)?.outcome?.label ??
                          (detailed ? "Checking selected visual…" : "Template")}
                        {item.generation?.attempts
                          ? ` · ${item.generation.attempts} attempts`
                          : ""}
                      </span>
                    )}
                    {sceneFigures(item, figureProposals).map((figure) => (
                      <span
                        key={figure.figureId}
                        className={`figure-treatment-badge ${figure.tone}`}
                        title={`Figure on page ${figure.page}`}
                      >
                        {figure.badge}
                      </span>
                    ))}
                  </div>
                </div>
              </button>
              <div className="reorder-actions scene-card-hover-actions">
                <button
                  type="button"
                  className="secondary scene-action-btn"
                  disabled={locked || index === 0}
                  aria-label={`Move scene ${index + 1} up`}
                  title={`Move scene ${index + 1} up`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onMove(index, index - 1);
                  }}
                >
                  ↑
                </button>
                <button
                  type="button"
                  className="secondary scene-action-btn"
                  disabled={locked || index === scenes.length - 1}
                  aria-label={`Move scene ${index + 1} down`}
                  title={`Move scene ${index + 1} down`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onMove(index, index + 1);
                  }}
                >
                  ↓
                </button>
                <button
                  type="button"
                  className="secondary scene-action-btn scene-action-delete"
                  disabled={locked || scenes.length === 1}
                  aria-label={`Delete scene ${index + 1}`}
                  title={`Delete scene ${index + 1}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onDelete(item.id);
                  }}
                >
                  ✕
                </button>
              </div>
            </li>
          );
        })}
      </ol>
      <article
        className="selected-shot-explanation"
        aria-live="polite"
        aria-label="Selected shot explanation"
      >
        <h3>
          Shot {scenes.findIndex((item) => item.id === scene.id) + 1}:{" "}
          {scene.title}
        </h3>
        <p>
          <strong>On screen:</strong>{" "}
          {notGenerated(scene, previewFor(scene.id))
            ? (previewFor(scene.id)?.outcome?.message ??
              "The requested visual is not available.")
            : (selectedSketch?.description ??
              `${STYLE_LABELS[styleOf(scene.visual?.template) ?? "diagram"]}. ${scene.title}.`)}
        </p>
        <p>
          <strong>Narration:</strong>{" "}
          {scene.narration.text || "No narration written for this shot."}
        </p>
        {notGenerated(scene, previewFor(scene.id)) ? (
          <NotGeneratedNotice
            sceneId={scene.id}
            reason={
              previewFor(scene.id)?.outcome?.message ??
              scene.unresolved?.find((i) => i.code === "scene_not_generated")
                ?.message ??
              ""
            }
            locked={locked}
          />
        ) : null}
        <p>
          {(scene.narration.end - scene.narration.start).toFixed(1)} seconds ·
          Select a thumbnail to inspect another shot.
        </p>
      </article>
      <button
        className="add-scene-sidebar-btn"
        disabled={locked}
        onClick={onAdd}
      >
        + Add scene
      </button>
      <p className="muted">
        Drag to reorder, use ↑ / ↓, or press Alt + Arrow on a scene. Keep at
        least one scene.
      </p>
    </>
  );
}

export function VideoStage({
  scene,
  preview,
  animaticData,
  animaticError,
  onSceneChange,
  seekSelection,
  sketches,
  scenes,
}: {
  scene: SceneSpec;
  preview: Preview;
  animaticData: AnimaticData;
  animaticError: AnimaticError;
  onSceneChange: (sceneId: string) => void;
  seekSelection: number;
  sketches: BoundSketch[];
  scenes: SceneSpec[];
}) {
  const { getSceneStatus } = useChangeBatches();
  const status = getSceneStatus(scene.id);
  return (
    <div className="video-stage">
      {/* One screen: the animatic, parked on the selected scene until played. */}
      <div className="stage-player-box">
        <AnimaticPlayer
          data={animaticData}
          error={animaticError}
          activeSceneId={scene.id}
          onSceneChange={onSceneChange}
          seekSelection={seekSelection}
          sketches={sketches}
          activeScene={scene}
          scenes={scenes}
        />
        {preview?.status === "unsupported" && (
          <p className="muted" role="note">
            This scene cannot be previewed yet
            {preview.reason ? `: ${preview.reason}` : "."}
          </p>
        )}
      </div>
      {/* Regeneration status sits under the player, above the scene inspector. */}
      {status.isRegenerating && (
        <div className="stage-regen-banner" role="status">
          <div className="stage-regen-header">
            <span className="stage-regen-spinner" aria-hidden="true" />
            <div>
              <h4 className="stage-regen-title">
                Regenerating scene: {scene.title}
              </h4>
              <p className="stage-regen-desc">
                Runs on the host dispatcher. This page updates automatically.
              </p>
            </div>
          </div>
          <ProgressTimeline steps={status.steps} />
          <LiveStatus
            className="check-intake-status stage-regen-status"
            text={status.taskMessage}
            busy
          />
        </div>
      )}
      {status.isStaged && (
        <div className="stage-staged-notice" role="status">
          <span>
            ⚡ <strong>Regeneration staged for this scene.</strong> Click{" "}
            <strong>Submit changes</strong> in the inspector below to begin
            generation.
          </span>
        </div>
      )}
      {status.isReady && (
        <div className="stage-ready-notice" role="status">
          <span>
            ✦ <strong>New animation ready for review!</strong> Inspect the diff
            and preview in the Change Requests section below.
          </span>
        </div>
      )}
    </div>
  );
}

export function VideoInspector({
  scene,
  preview,
  sceneIndex = 0,
  onUpdateScene,
  editor,
  state,
  projectId,
  figureProposals = [],
  figureImages = {},
  changeRequests,
  evidence,
  evidenceCount = 0,
}: {
  scene: SceneSpec;
  preview?: Preview;
  sceneIndex?: number;
  /** "Request a change" with Save / Submit, shown at the bottom of the edit card. */
  changeRequests?: ReactNode;
  /** Evidence list, shown in the scene information column. */
  evidence?: ReactNode;
  evidenceCount?: number;
  onUpdateScene: (change: Partial<SceneSpec>) => void;
  editor?: DraftEditor;
  state?: EditorState;
  projectId?: string;
  figureProposals?: readonly FigureProposal[];
  figureImages?: Record<string, string>;
}) {
  const figures = sceneFigures(scene, figureProposals, figureImages);
  const { detailed } = useChangeBatches();
  const generation = scene.generation;
  const outcome = preview?.outcome;
  const generatedCode =
    scene.visual?.adapter === "manim_code" ||
    scene.visual?.adapter === "blender_code";
  const codeFallback = generatedCode
    ? (scene.visual?.params as unknown as CodeScene).fallback
    : null;
  const rawTemplate = scene.visual?.template?.split("@")[0] || "concept_sketch";
  const vizTemplate = rawTemplate
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
  const rawAdapter = scene.visual?.adapter ?? "manim";
  const vizAdapter = rawAdapter.charAt(0).toUpperCase() + rawAdapter.slice(1);
  // Blender scenes render with fast Workbench shading unless the author opts into
  // realistic Cycles rendering for this scene (much slower on CPU).
  const renderStyle =
    scene.visual?.params?.render_style === "realistic" ? "realistic" : "shaded";

  const formatSource = (s: NonNullable<SceneSpec["sources"]>[number]) => {
    if (!s) return "";
    const anchor = s.anchor as any;
    if (anchor?.page != null) return `Page ${anchor.page}`;
    if (anchor?.columns) return `Table (${anchor.columns.join(", ")})`;
    if (s.evidence_id)
      return s.evidence_id.replace(/^ev_/, "").replaceAll("_", " ");
    return "Source data";
  };

  const sourcesText = scene.sources?.length
    ? scene.sources.map(formatSource).filter(Boolean).join(", ")
    : "None cited";

  const checks = outcome
    ? [
        { label: "Checks", value: outcome.static_status },
        { label: "Render", value: outcome.generation_render_status },
        { label: "Visual QA", value: outcome.qa_status.replaceAll("_", " ") },
      ]
    : [];
  const notes = [
    ...(generation?.reason ? [generation.reason] : []),
    ...(generation?.qa_notes ?? []),
  ].filter((note, index, all) => all.indexOf(note) === index);
  const status = sceneStatus(scene, preview);

  return (
    <div className="scene-inspector">
      <div className="scene-inspector-grid">
        <section className="scene-edit-card" aria-label="Edit this scene">
          <div className="scene-title-row">
            <TextField
              label="Scene title"
              value={scene.title}
              onChange={(title) => onUpdateScene({ title })}
            />
            <Duration
              key={scene.id}
              minimum={Math.max(
                0,
                ...(scene.overlays ?? []).map((overlay) => overlay.at),
              )}
              value={scene.narration.end - scene.narration.start}
              onChange={(duration) =>
                onUpdateScene({
                  narration: {
                    ...scene.narration,
                    end: scene.narration.start + duration,
                  },
                })
              }
            />
          </div>

          <div className="scene-field">
            <label htmlFor="scene-narration" className="scene-field-label">
              Narration
            </label>
            <textarea
              id="scene-narration"
              aria-label="Narration"
              className="scene-narration"
              rows={4}
              value={scene.narration.text}
              placeholder="Enter narration for this scene..."
              onChange={(e) =>
                onUpdateScene({
                  narration: { ...scene.narration, text: e.target.value },
                })
              }
            />
          </div>

          {!detailed && !generatedCode && (
            <details className="scene-mini-details scene-settings">
              <summary>
                Template parameters · {scene.visual?.template ?? "None"}
              </summary>
              <div className="scene-more-body flush">
                {Object.entries(scene.visual?.params ?? {}).map(
                  ([name, value]) => (
                    <JsonParameter
                      key={`${scene.id}-${name}`}
                      name={name}
                      value={value}
                      onChange={(next) => {
                        if (scene.visual)
                          onUpdateScene({
                            visual: {
                              ...scene.visual,
                              params: { ...scene.visual.params, [name]: next },
                            },
                          });
                      }}
                    />
                  ),
                )}
                {!Object.keys(scene.visual?.params ?? {}).length && (
                  <p className="muted">No editable parameters on this scene.</p>
                )}
              </div>
            </details>
          )}

          {(scene.unresolved ?? []).length > 0 && (
            <details className="scene-mini-details scene-settings">
              <summary>
                Unresolved scene issues
                <span className="scene-count">{scene.unresolved?.length}</span>
              </summary>
              <Issues issues={scene.unresolved ?? []} />
            </details>
          )}

          {changeRequests}
        </section>

        <aside className="scene-inspector-side" aria-label="About this scene">
          <dl className="scene-facts">
            <div>
              <dt>Visual</dt>
              <dd>
                {detailed
                  ? (scene.direction?.visual_intent ?? "Custom shot")
                  : vizTemplate}
              </dd>
            </div>
            <div>
              <dt>Renderer</dt>
              <dd>
                {vizAdapter
                  .replace("_code", "")
                  .replace(/^\w/, (c) => c.toUpperCase())}
                {(scene.visual?.adapter === "blender" ||
                  scene.visual?.adapter === "blender_code") &&
                  ` · ${renderStyle === "realistic" ? "Cycles" : "Workbench"}`}
              </dd>
            </div>
            <div>
              <dt>Sources</dt>
              <dd>{sourcesText}</dd>
            </div>
            <div>
              <dt>Timing</dt>
              <dd>
                {scene.narration.start.toFixed(1)}–
                {scene.narration.end.toFixed(1)} s ·{" "}
                {scene.evidence_label.replaceAll("_", " ")}
              </dd>
            </div>
          </dl>

          {generation && (
            <section
              className={`scene-generation ${status.tone}`}
              aria-label="Animation generation"
            >
              <div className="scene-generation-head">
                <span className={`scene-dot ${status.tone}`} aria-hidden />
                <strong>
                  {outcome?.label ??
                    (generation.route === "generated"
                      ? generation.review_status === "needs_review"
                        ? "Generated · needs your review"
                        : "Generated animation"
                      : generation.route === "fallback"
                        ? "Not generated"
                        : "Template animation")}
                </strong>
                <span className="scene-muted">
                  {generation.attempts}{" "}
                  {generation.attempts === 1 ? "attempt" : "attempts"}
                </span>
              </div>
              {checks.length > 0 && (
                <ul className="scene-check-chips">
                  {checks.map((check) => (
                    <li key={check.label} className={checkTone(check.value)}>
                      {check.label}: {check.value}
                    </li>
                  ))}
                </ul>
              )}
              {outcome?.selected_candidate && (
                <p className="scene-muted">
                  Showing candidate {outcome.selected_candidate}.
                </p>
              )}
              {editor && outcome?.alternative_available && (
                <AlternativeVisual editor={editor} sceneId={scene.id} />
              )}
              {editor && codeFallback && !outcome?.alternative_selected && (
                <AlternativeVisual
                  editor={editor}
                  sceneId={scene.id}
                  useTemplate
                />
              )}
              {notes.length > 0 && (
                <details className="scene-mini-details">
                  <summary>Review notes ({notes.length})</summary>
                  <ul>
                    {notes.map((note, index) => (
                      <li key={index}>{note.replace(/^Style note:\s*/, "")}</li>
                    ))}
                  </ul>
                </details>
              )}
              <FigureCoverageList
                projectId={projectId}
                generation={generation}
              />
              <details className="scene-mini-details">
                <summary>Generation checks</summary>
                {outcome && (
                  <dl className="scene-facts compact">
                    <div>
                      <dt>Requested</dt>
                      <dd>
                        {outcome.requested_renderer?.replaceAll("_", " ") ??
                          "Automatic"}
                      </dd>
                    </div>
                    <div>
                      <dt>Selected</dt>
                      <dd>
                        {outcome.selected_adapter?.replaceAll("_", " ") ??
                          "Unavailable"}
                      </dd>
                    </div>
                    <div>
                      <dt>Generator</dt>
                      <dd>
                        {outcome.generated_adapter?.replaceAll("_", " ") ??
                          "Not attempted"}
                      </dd>
                    </div>
                  </dl>
                )}
                <ol className="scene-attempts">
                  {(generation.history ?? []).map((attempt) => (
                    <li key={attempt.attempt}>
                      <span>
                        {attempt.outcome.replaceAll("_", " ")} ·{" "}
                        {attempt.seconds.toFixed(1)} s
                      </span>
                      {projectId && attempt.source && (
                        <a
                          target="_blank"
                          rel="noreferrer"
                          href={`/v1/projects/${encodeURIComponent(projectId)}/scene-source/by-hash/${encodeURIComponent(attempt.source.sha256)}`}
                        >
                          Candidate code
                        </a>
                      )}
                      {attempt.issues?.length ? (
                        <span className="scene-muted">
                          {attempt.issues.join("; ")}
                        </span>
                      ) : null}
                    </li>
                  ))}
                </ol>
              </details>
            </section>
          )}
          {!generation &&
            editor &&
            codeFallback &&
            !outcome?.alternative_selected && (
              <AlternativeVisual
                editor={editor}
                sceneId={scene.id}
                useTemplate
              />
            )}

          {figures.length > 0 && (
            <details className="scene-more-item">
              <summary>
                Paper figures
                <span className="scene-count">{figures.length}</span>
              </summary>
              <div className="scene-more-body">
                <ul className="scene-figure-strip">
                  {figures.map((figure) => (
                    <li key={figure.figureId} className="scene-figure-tile">
                      {figure.imageUrl ? (
                        <img
                          src={figure.imageUrl}
                          alt={`Source figure on page ${figure.page}`}
                        />
                      ) : (
                        <span className="scene-figure-tile-empty" />
                      )}
                      <span className="scene-figure-tile-meta">
                        p. {figure.page}
                        <span className={`scene-chip ${figure.tone}`}>
                          {figure.badge}
                        </span>
                      </span>
                      {figure.missing.length > 0 && (
                        <span className="scene-figure-tile-missing">
                          {figure.missing.join(" · ")}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
                {projectId && (
                  <Link
                    className="scene-link-button"
                    to={paths.preferences(projectId)}
                  >
                    Change figure treatment on Preferences
                  </Link>
                )}
              </div>
            </details>
          )}

          {evidence && (
            <details
              className="scene-more-item scene-evidence"
              aria-label="Evidence panel"
            >
              <summary>
                Evidence
                <span className="scene-count">{evidenceCount}</span>
              </summary>
              {evidence}
            </details>
          )}
        </aside>
      </div>
    </div>
  );
}

/** Settings that apply to every scene: palette and look, voice and audio. */
export function VideoSettings({
  editor,
  state,
}: {
  editor: DraftEditor;
  state: EditorState;
}) {
  return (
    <details className="review-block video-settings">
      <summary>
        <span className="review-title">Video settings</span>
        <span className="review-counts">
          <span className="review-count muted">
            Visual style · Voiceover &amp; audio · applies to all scenes
          </span>
        </span>
      </summary>
      <div className="video-settings-body">
        <section aria-label="Visual style">
          <h3 className="scene-card-title">Visual style</h3>
          <StyleEditor
            editor={editor}
            locked={editor.state.status === "freezing"}
          />
        </section>
        <section aria-label="Voiceover and audio">
          <h3 className="scene-card-title">Voiceover &amp; audio</h3>
          <VoicePanel root={editor.url} />
          <AttachResults editor={editor} state={state} />
        </section>
      </div>
    </details>
  );
}

/** Chip tone for one generation check value ("passed", "failed", "advisory", …). */
function checkTone(value: string): string {
  const v = value.toLowerCase();
  if (/(pass|ok|succeed|rendered|accepted)/.test(v)) return "good";
  if (/(fail|reject|error|blocked)/.test(v)) return "bad";
  if (/(not attempted|skipped|unavailable|n\/a)/.test(v)) return "muted";
  return "warn";
}

/** One status for the scene summary line and the generation card. */
export function sceneStatus(
  scene: SceneSpec,
  preview?: Preview,
): { label: string; tone: "good" | "warn" | "bad" | "muted" } {
  if (notGenerated(scene, preview))
    return { label: "Not generated", tone: "bad" };
  const generation = scene.generation;
  if (!generation) return { label: "Template", tone: "muted" };
  if (generation.route === "fallback")
    return { label: "Fallback", tone: "warn" };
  if (generation.review_status === "needs_review")
    return { label: "Needs review", tone: "warn" };
  return { label: "Generated", tone: "good" };
}

type Generation = NonNullable<SceneSpec["generation"]>;
type InventoryItem = Generation["inventory"] extends (infer T)[] | undefined
  ? T
  : never;

/**
 * Figure coverage for a generated scene. Newer scenes keep the source-figure inventory
 * in a stored file (`inventory_ref`) to keep the storyboard small (2026-11-20); older
 * ones still carry it inline.
 */
function FigureCoverageList({
  projectId,
  generation,
}: {
  projectId?: string | undefined;
  generation: Generation;
}) {
  const inline = generation.inventory ?? [];
  const sha = generation.inventory_ref?.sha256;
  const [loaded, setLoaded] = useState<InventoryItem[] | null>(null);
  useEffect(() => {
    setLoaded(null);
    if (inline.length || !sha || !projectId) return;
    let cancelled = false;
    fetch(
      `/v1/projects/${encodeURIComponent(projectId)}/scene-review/by-hash/${encodeURIComponent(sha)}`,
    )
      .then((response) => (response.ok ? response.json() : []))
      .then((items: InventoryItem[]) => {
        if (!cancelled) setLoaded(Array.isArray(items) ? items : []);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [projectId, sha, inline.length]);
  const inventory = inline.length ? inline : (loaded ?? []);
  if (!inventory.length) return null;
  return (
    <details>
      <summary>
        Figure coverage:{" "}
        {(generation.coverage ?? []).filter((c) => c.status === "shown").length}
        /{inventory.length} items shown
      </summary>
      <ul>
        {inventory.map((item) => {
          const coverage = generation.coverage?.find(
            (c) => c.item_id === item.id,
          );
          return (
            <li key={item.id}>
              {item.description} — {coverage?.status ?? "Unreviewed"}
              {coverage?.reason ? `: ${coverage.reason}` : ""}
            </li>
          );
        })}
      </ul>
    </details>
  );
}

/** A Detailed scene whose code generation failed: it waits for a retry and is never
 * shown as its template (owner, 2026-11-20). */
export function notGenerated(
  scene: {
    unresolved?: { code: string }[] | undefined;
  },
  preview?: Preview,
): boolean {
  if (preview?.outcome) return preview.outcome.render_blocked;
  return Boolean(
    scene.unresolved?.some((issue) => issue.code === "scene_not_generated"),
  );
}

function AlternativeVisual({
  editor,
  sceneId,
  useTemplate = false,
}: {
  editor: DraftEditor;
  sceneId: string;
  useTemplate?: boolean;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function choose() {
    if (busy || editor.state.status !== "saved" || editor.state.conflict)
      return;
    setBusy(true);
    setError("");
    editor.publish({ status: "freezing" });
    try {
      await request(
        `${editor.url}/scenes/${encodeURIComponent(sceneId)}/alternative`,
        "POST",
        {
          base_revision: editor.state.draft.base_revision,
          expected_version: editor.state.draft.version,
          use_template: useTemplate,
        },
      );
      await editor.loadLatest();
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Could not select alternative.",
      );
      editor.publish({ status: "saved" });
    } finally {
      setBusy(false);
    }
  }
  return (
    <div>
      <button
        type="button"
        className="secondary"
        disabled={
          busy ||
          editor.state.status !== "saved" ||
          Boolean(editor.state.conflict)
        }
        onClick={() => void choose()}
      >
        {busy
          ? "Selecting…"
          : useTemplate
            ? "Use template alternative"
            : "Use this available alternative"}
      </button>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

function NotGeneratedNotice({
  sceneId,
  reason,
  locked,
}: {
  sceneId: string;
  reason: string;
  locked: boolean;
}) {
  const { stageRegenerate, getSceneStatus } = useChangeBatches();
  const status = getSceneStatus(sceneId);
  return (
    <div className="not-generated-notice" role="status">
      <p>
        <strong>Not generated yet.</strong>{" "}
        {reason.replace(/^Not generated yet:\s*/, "")}
      </p>
      <button
        type="button"
        disabled={locked || status.isStaged || status.isRegenerating}
        onClick={() =>
          stageRegenerate({ surface: "video", item: sceneId }, undefined)
        }
      >
        {status.isRegenerating
          ? "Generating…"
          : status.isStaged
            ? "✓ Retry staged (click Submit changes)"
            : "Retry generation"}
      </button>
    </div>
  );
}
