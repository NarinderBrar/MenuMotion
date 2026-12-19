import type { ReactNode } from "react";
import type {
  ProjectSpec,
  SceneSpec,
} from "../../../../packages/spec-types/src/generated.ts";
import type { DraftEditor, EditorState, Plan } from "../logic.ts";
import { ChangeRequests } from "../ChangeRequests.tsx";
import { ProductionPanel } from "../ProductionPanel.tsx";
import { ProjectBar } from "./StudioNav.tsx";
import { SourceReview } from "./SourceReview.tsx";

export type Tab = "Video" | "Lab" | "Page";
export type Panel = "Items" | "Inspector" | "Evidence";

export function WorkspaceHeader({
  editor,
  state,
  document,
  tab,
  panel,
  onTab,
  onPanel,
  locked,
  busy,
  plan,
  planStatus,
  scene,
  chapter,
  sectionIndex,
  children,
}: {
  editor: DraftEditor;
  state: EditorState;
  document: ProjectSpec;
  tab: Tab;
  panel: Panel;
  onTab: (tab: Tab) => void;
  onPanel: (panel: Panel) => void;
  locked: boolean;
  busy: boolean;
  plan: Plan | null;
  planStatus: string;
  scene: SceneSpec;
  chapter: NonNullable<ProjectSpec["lab"]>["chapters"][number] | undefined;
  sectionIndex: number;
  /** Renders the panels; receives the change-requests box to place inside them. */
  children: (changeRequests: ReactNode) => ReactNode;
}) {
  const section = document.page.sections[sectionIndex];
  const changeTarget =
    tab === "Video"
      ? scene
        ? { surface: "video" as const, item: scene.id }
        : null
      : tab === "Lab"
        ? chapter
          ? { surface: "lab" as const, item: chapter.id }
          : null
        : section
          ? { surface: "page" as const, item: String(sectionIndex) }
          : null;
  return (
    <>
      <ProjectBar
        title={document.page.title}
        meta={`Storyboard workspace · Revision ${state.draft.base_revision} · Draft ${state.draft.version}`}
        projectId={document.project_id}
        activeSection="storyboard"
      />

      <div className="storyboard-editor">
        <main className="workspace modern-workspace-shell">
          <div className="tabs" role="tablist" aria-label="Revision content">
            {(["Video", "Lab", "Page"] as const)
              .filter(
                (value) =>
                  plan?.outputs?.[
                    value.toLowerCase() as "video" | "lab" | "page"
                  ] !== false,
              )
              .map((value) => (
                <button
                  key={value}
                  role="tab"
                  id={`tab-${value}`}
                  aria-selected={tab === value}
                  aria-controls="content-panel"
                  onClick={() => onTab(value)}
                >
                  {value}
                </button>
              ))}
          </div>
          <div
            className="mobile-tabs"
            role="tablist"
            aria-label="Workspace panels"
          >
            {(["Items", "Inspector", "Evidence"] as const).map((value) => (
              <button
                key={value}
                role="tab"
                aria-selected={panel === value}
                onClick={() => onPanel(value)}
              >
                {value}
              </button>
            ))}
          </div>
          <div
            className="workspace-grid"
            id="content-panel"
            role="tabpanel"
            aria-labelledby={`tab-${tab}`}
          >
            {children(
              <ChangeRequests
                editor={editor}
                state={state}
                target={changeTarget}
                embedded={tab === "Video"}
              />,
            )}
          </div>
          {/* Plan checks are resolved by the planner before review; no issue list here. */}
          {tab === "Video" && (
            <SourceReview
              review={plan?.source_review}
              sceneTitles={Object.fromEntries(
                document.storyboard.scenes.map((s) => [s.id, s.title]),
              )}
              sceneOrder={document.storyboard.scenes.map((s) => s.id)}
            />
          )}
          {planStatus && <p role="status">{planStatus}</p>}
          <p role="status" aria-live="polite" data-testid="save-status">
            {
              {
                // Only messages that need attention (owner, 2026-11-20).
                saved: "",
                pending: "Unsaved changes · autosaving…",
                saving: "Saving draft…",
                conflict: "Saving paused: draft conflict.",
                error:
                  "Save failed. Your edits remain here; use Save draft to retry.",
                freezing: "Saving revision…",
              }[state.status]
            }
            {state.draft.dirty && " · Changes since frozen revision"}
          </p>
          {state.error && <p role="alert">{state.error}</p>}
          {state.conflict && (
            <section className="conflict" role="alert">
              <h2>Draft conflict</h2>
              <p>{state.conflict.message}</p>
              <p>
                Load latest replaces your local edits with the current server
                draft. Copy any text you want to keep first.
              </p>
              <h3>Server diff</h3>
              <pre>
                {JSON.stringify(state.conflict.diff, null, 2) ??
                  "Diff unavailable"}
              </pre>
              <button onClick={() => void editor.loadLatest()}>
                Load latest
              </button>
            </section>
          )}
          <footer
            className="workspace-footer-actions"
            aria-label="Storyboard actions"
          >
            <div className="draft-save-actions">
              <button
                disabled={locked || busy}
                onClick={() => void editor.save()}
              >
                Save draft
              </button>
              <button
                className="secondary"
                disabled={locked || busy}
                onClick={() => void editor.freeze()}
              >
                Save as revision
              </button>
            </div>
            <div className="storyboard-main-actions">
              <ProductionPanel state={state} />
              <button
                type="button"
                className="subbar-btn secondary-btn"
                onClick={() => {
                  const el = window.document.querySelector(
                    ".change-requests textarea",
                  ) as HTMLTextAreaElement | null;
                  if (el) {
                    el.focus();
                    el.scrollIntoView({ behavior: "smooth", block: "center" });
                  }
                }}
              >
                💬 Request changes
              </button>
              <div className="subbar-export-wrap">
                <button
                  type="button"
                  className="subbar-btn export-btn"
                  onClick={() => {
                    const jsonBlob = new Blob(
                      [JSON.stringify(document, null, 2)],
                      {
                        type: "application/json",
                      },
                    );
                    const url = URL.createObjectURL(jsonBlob);
                    const a = window.document.createElement("a");
                    a.href = url;
                    a.download = `storyboard-${document.project_id}.json`;
                    a.click();
                    URL.revokeObjectURL(url);
                  }}
                >
                  ⤓ Export ∨
                </button>
              </div>
            </div>
          </footer>
        </main>
      </div>
    </>
  );
}
