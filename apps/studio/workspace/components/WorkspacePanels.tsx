import type {
  Issue,
  ProjectSpec,
  SourceRef,
} from "../../../../packages/spec-types/src/generated.ts";
import type { DraftEditor, EditorState } from "../logic.ts";
import type { useScenePreviews } from "../scene-previews.ts";
import { Evidence } from "./FormControls.tsx";
import {
  LabInspector,
  LabItems,
  LabStage,
  PageInspector,
  PageItems,
  PageStage,
} from "./LabPageTabs.tsx";
import {
  sceneStatus,
  VideoInspector,
  VideoItems,
  VideoSettings,
  VideoStage,
} from "./VideoTab.tsx";
import type { Panel, Tab } from "./WorkspaceHeader.tsx";
import type { ReactNode } from "react";
import { useState } from "react";
import type { BoundSketch } from "../motion-sketch.ts";
import { findSketch } from "../motion-sketch.ts";
import { MotionSketch } from "../MotionSketch.tsx";

type PreviewState = ReturnType<typeof useScenePreviews>;

export interface WorkspacePanelsProps {
  /** Change requests, placed between the scene strip and the scene fields. */
  changeRequests?: ReactNode;
  tab: Tab;
  panel: Panel;
  editor: DraftEditor;
  state: EditorState;
  document: ProjectSpec;
  scenes: ProjectSpec["storyboard"]["scenes"];
  scene: ProjectSpec["storyboard"]["scenes"][number];
  chapter: NonNullable<ProjectSpec["lab"]>["chapters"][number] | undefined;
  section: ProjectSpec["page"]["sections"][number] | undefined;
  sectionIndex: number;
  previewChapter: string | null;
  locked: boolean;
  previews: PreviewState;
  sketches: BoundSketch[];
  /** Source figure image URLs by evidence ID, from the plan. */
  figureImages: Record<string, string>;
  edit: (change: Partial<ProjectSpec>) => void;
  updateScene: (
    change: Partial<ProjectSpec["storyboard"]["scenes"][number]>,
  ) => void;
  updateSection: (
    change: Partial<ProjectSpec["page"]["sections"][number]>,
  ) => void;
  move: (from: number, to: number) => void;
  choose: () => void;
  addScene: () => void;
  deleteScene: (id: string) => void;
  setSceneId: (id: string) => void;
  setChapterId: (id: string) => void;
  setPreviewChapter: (id: string | null) => void;
  setSectionIndex: (index: number) => void;
}

export function WorkspacePanels({ panels }: { panels: WorkspacePanelsProps }) {
  const [seekSelection, setSeekSelection] = useState(0);
  const {
    changeRequests,
    tab,
    panel,
    editor,
    state,
    document,
    scenes,
    scene,
    chapter,
    section,
    sectionIndex,
    previewChapter,
    locked,
    previews,
    sketches,
    figureImages,
    edit,
    updateScene,
    updateSection,
    move,
    choose,
    addScene,
    deleteScene,
    setSceneId,
    setChapterId,
    setPreviewChapter,
    setSectionIndex,
  } = panels;
  const sources: SourceRef[] =
    tab === "Video"
      ? scene.sources
      : tab === "Lab"
        ? (chapter?.sources ?? [])
        : (section?.evidence_ids ?? []).flatMap((id) => {
            const item = document.evidence.items.find(
              (candidate) => candidate.id === id,
            );
            return item ? [{ evidence_id: id, anchor: item.source }] : [];
          });
  const unresolved: Issue[] =
    tab === "Video"
      ? (scene.unresolved ?? [])
      : tab === "Lab"
        ? (chapter?.unresolved ?? [])
        : [];
  const totalDuration = scenes
    .reduce((acc, s) => acc + (s.narration.end - s.narration.start), 0)
    .toFixed(1);

  if (tab === "Video") {
    const sceneIdx = scenes.findIndex((s) => s.id === scene.id);
    const sceneSummaryStatus = sceneStatus(
      scene,
      previews.data?.previews.find((p) => p.scene_id === scene.id),
    );
    return (
      <div className="workspace-studio-layout video-tab-layout">
        <div className="video-studio-grid">
          {/* Left Column: Vertical Scenes List */}
          <section
            className={`panel scenes-left-sidebar ${panel === "Items" ? "mobile-active" : ""}`}
            aria-label="Scenes list"
          >
            <div className="scenes-sidebar-header">
              <h3>Scenes ({scenes.length})</h3>
              <span className="scenes-total-badge">
                Total: {totalDuration} s
              </span>
            </div>
            <VideoItems
              sketches={sketches}
              scenes={scenes}
              scene={scene}
              locked={locked}
              previewFor={(id) =>
                previews.data?.previews.find(
                  (preview) => preview.scene_id === id,
                )
              }
              onSelect={(id) => {
                setSceneId(id);
                setSeekSelection((value) => value + 1);
                choose();
              }}
              onMove={move}
              onDelete={deleteScene}
              onAdd={addScene}
              figureProposals={
                document.storyboard.figure_workflow?.proposals ?? []
              }
            />
          </section>

          {/* Center Column: Video Preview & Stage */}
          <section
            className={`panel stage-deck center-stage-deck ${panel === "Inspector" ? "mobile-active" : ""}`}
            aria-label="Preview and Simulation Stage"
          >
            <VideoStage
              scene={scene}
              preview={previews.data?.previews.find(
                (p) => p.scene_id === scene.id,
              )}
              animaticData={previews.data}
              animaticError={previews.error}
              sketches={sketches}
              onSceneChange={setSceneId}
              seekSelection={seekSelection}
              scenes={scenes}
            />
          </section>
        </div>
        <details
          className="panel scene-inspector-disclosure workspace-disclosure mobile-active"
          aria-label="Scene Inspector"
        >
          <summary className="scene-summary">
            <span className="scene-summary-title">
              <span className="scene-summary-index">
                Scene {String(sceneIdx + 1).padStart(2, "0")}
              </span>
              {scene.title}
            </span>
            <span className="scene-summary-chips">
              <span className="scene-chip muted">
                {(scene.narration.end - scene.narration.start).toFixed(1)} s
              </span>
              {scene.visual?.adapter && (
                <span className="scene-chip muted">
                  {scene.visual.adapter.startsWith("blender")
                    ? "Blender"
                    : scene.visual.adapter.startsWith("manim")
                      ? "Manim"
                      : scene.visual.adapter.replace(/^\w/, (c) =>
                          c.toUpperCase(),
                        )}
                </span>
              )}
              <span className={`scene-chip ${sceneSummaryStatus.tone}`}>
                {sceneSummaryStatus.label}
              </span>
            </span>
          </summary>
          <div className="scene-inspector-body">
            <fieldset disabled={locked} className="editor-fields">
              <VideoInspector
                scene={scene}
                preview={previews.data?.previews.find(
                  (preview) => preview.scene_id === scene.id,
                )}
                sceneIndex={sceneIdx >= 0 ? sceneIdx : 0}
                onUpdateScene={updateScene}
                editor={editor}
                state={state}
                projectId={document.project_id}
                figureProposals={
                  document.storyboard.figure_workflow?.proposals ?? []
                }
                figureImages={figureImages}
                changeRequests={changeRequests}
                evidenceCount={sources.length}
                evidence={
                  <Evidence
                    document={document}
                    sources={sources}
                    unresolved={unresolved}
                  />
                }
              />
            </fieldset>
          </div>
        </details>
        <VideoSettings editor={editor} state={state} />
      </div>
    );
  }

  return (
    <div className="workspace-studio-layout">
      {/* Tier 1: Top Stage Canvas / Player */}
      <section
        className={`panel stage-deck ${panel === "Inspector" ? "mobile-active" : ""}`}
        aria-label="Preview and Simulation Stage"
      >
        {tab === "Lab" && (
          <LabStage
            lab={document.lab}
            evidence={document.evidence}
            previewChapter={previewChapter}
            projectUrl={editor.url}
          />
        )}
        {tab === "Page" && (
          <PageStage document={document} projectUrl={editor.url} />
        )}
      </section>

      {/* Tier 2: Horizontal Timeline / Sequence Strip */}
      <section
        className={`panel timeline-filmstrip-deck ${panel === "Items" ? "mobile-active" : ""}`}
        aria-label={`${tab} items timeline`}
      >
        <div className="timeline-header">
          <h2>{tab === "Lab" ? "Chapters Sequence" : "Sections"}</h2>
        </div>
        {tab === "Lab" && (
          <LabItems
            lab={document.lab}
            evidence={document.evidence}
            selectedId={chapter?.id ?? ""}
            locked={locked}
            projectUrl={editor.url}
            savedVersion={state.draft.version}
            onChangeLab={(lab) => edit({ lab })}
            onSelectChapter={(id) => {
              setChapterId(id);
              choose();
            }}
            onPreviewChapter={(id) => {
              setChapterId(id);
              setPreviewChapter(id);
              choose();
            }}
            onOpenChapter={(id) => {
              setChapterId(id);
              setPreviewChapter(id);
              choose();
            }}
          />
        )}
        {tab === "Page" && (
          <PageItems
            sections={document.page.sections}
            sectionIndex={sectionIndex}
            onSelect={(index) => {
              setSectionIndex(index);
              choose();
            }}
          />
        )}
      </section>

      {changeRequests}
      {/* Tier 3: Inspector Deck (Controls & Evidence) */}
      <div className="inspector-deck">
        <details
          className={`panel inspector-main workspace-disclosure ${panel === "Inspector" ? "mobile-active" : ""}`}
          aria-label="Inspector"
        >
          <summary>{`${tab} Inspector`}</summary>
          <fieldset disabled={locked} className="editor-fields">
            {tab === "Lab" && (
              <LabInspector
                lab={document.lab}
                evidence={document.evidence}
                selectedId={chapter?.id ?? ""}
                onChangeLab={(lab) => edit({ lab })}
              />
            )}
            {tab === "Page" && (
              <PageInspector
                document={document}
                section={section}
                onUpdatePage={(title) =>
                  edit({ page: { ...document.page, title } })
                }
                onUpdateSection={updateSection}
              />
            )}
          </fieldset>
        </details>
        <details
          className={`panel evidence workspace-disclosure ${panel === "Evidence" ? "mobile-active" : ""}`}
          aria-label="Evidence panel"
        >
          <summary>Evidence</summary>
          <Evidence
            document={document}
            sources={sources}
            unresolved={unresolved}
          />
        </details>
      </div>
    </div>
  );
}
