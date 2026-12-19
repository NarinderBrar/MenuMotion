import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { StudioScreen } from "../app/StudioScreen.tsx";
import { paths } from "../app/routes.ts";
import { DraftNavigationGuard } from "./components/DraftNavigationGuard.tsx";
import type {
  PageSection,
  ProjectSpec,
  SceneSpec,
} from "../../../packages/spec-types/src/generated.ts";
import {
  ApiError,
  DraftEditor,
  newScene,
  reorder,
  request,
  retime,
} from "./logic.ts";
import type { Draft, EditorState, Plan } from "./logic.ts";
import "./workspace.css";

import { useScenePreviews } from "./scene-previews.ts";
import { NarrationProvider } from "./NarrationContext.tsx";
import { ChangeBatchesProvider } from "./ChangeBatchesContext.tsx";
import { isDetailedStoryboard } from "./scene-style.ts";

import type { IntakeView } from "../app/pages/check-logic.ts";
import { StoryboardProgress } from "./components/StoryboardProgress.tsx";
import { WorkspacePanels } from "./components/WorkspacePanels.tsx";
import { WorkspaceHeader } from "./components/WorkspaceHeader.tsx";
import type { Panel, Tab } from "./components/WorkspaceHeader.tsx";
function Workspace({
  editor,
  state,
  onRemoteDraft,
}: {
  editor: DraftEditor;
  state: EditorState;
  onRemoteDraft?: () => void;
}) {
  const [searchParams] = useSearchParams();
  const requestedScene = searchParams.get("scene");
  const [tab, setTab] = useState<Tab>("Video");
  const [panel, setPanel] = useState<Panel>("Inspector");
  const [sceneId, setSceneId] = useState(
    state.document.storyboard.scenes.find(
      (scene) => scene.id === requestedScene,
    )?.id ?? state.document.storyboard.scenes[0].id,
  );
  const [chapterId, setChapterId] = useState(
    state.document.lab?.chapters[0]?.id ?? "",
  );
  useEffect(() => {
    if (
      requestedScene &&
      state.document.storyboard.scenes.some(
        (scene) => scene.id === requestedScene,
      )
    )
      setSceneId(requestedScene);
  }, [requestedScene]);
  const [previewChapter, setPreviewChapter] = useState<string | null>(null);
  const [sectionIndex, setSectionIndex] = useState(0);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [planStatus, setPlanStatus] = useState("Loading plan checks…");
  const previews = useScenePreviews(state.document.project_id, state);
  const document = state.document;
  const detailed = plan?.production_style
    ? plan.production_style === "detailed"
    : isDetailedStoryboard(document.storyboard);
  const scenes = document.storyboard.scenes;
  const scene = scenes.find((item) => item.id === sceneId) ?? scenes[0];
  const chapter =
    document.lab?.chapters.find((item) => item.id === chapterId) ??
    document.lab?.chapters[0];
  const section = document.page.sections[sectionIndex];
  const locked = Boolean(state.conflict) || state.status === "freezing";
  const busy = state.status === "saving" || state.status === "freezing";
  useEffect(() => {
    let cancelled = false;
    setPlanStatus("Loading plan checks…");
    request<Plan>(`${editor.url}/plan?draft_version=${state.draft.version}`)
      .then((result) => {
        if (!cancelled) {
          setPlan(result);
          setPlanStatus("");
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setPlan(null);
          setPlanStatus(
            error instanceof ApiError && error.status === 404
              ? "No plan exists yet. Approval is unavailable."
              : "Plan checks unavailable. Reload the workspace to retry.",
          );
        }
      });
    return () => {
      cancelled = true;
    };
  }, [editor, state.draft.base_revision, state.draft.version]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (
        ["pending", "saving", "error", "conflict", "freezing"].includes(
          editor.state.status,
        )
      ) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [editor]);
  const edit = (change: Partial<ProjectSpec>) =>
    editor.edit({ ...editor.state.document, ...change });
  const updateScene = (change: Partial<SceneSpec>) =>
    edit({
      storyboard: {
        ...document.storyboard,
        scenes: retime(
          scenes.map((item) =>
            item.id === scene.id ? { ...item, ...change } : item,
          ),
        ),
      },
    });
  const updateSection = (change: Partial<PageSection>) =>
    edit({
      page: {
        ...document.page,
        sections: document.page.sections.map((item, index) =>
          index === sectionIndex ? { ...item, ...change } : item,
        ),
      },
    });
  const move = (from: number, to: number) =>
    edit({
      storyboard: { ...document.storyboard, scenes: reorder(scenes, from, to) },
    });
  const choose = () => setPanel("Inspector");
  const addScene = () => {
    const added = newScene(`scene-${crypto.randomUUID()}`);
    edit({
      storyboard: {
        ...document.storyboard,
        scenes: retime([...scenes, added]),
      },
    });
    setSceneId(added.id);
    choose();
  };
  const deleteScene = (id: string) =>
    edit({
      storyboard: {
        ...document.storyboard,
        scenes: retime(scenes.filter((candidate) => candidate.id !== id)),
      },
    });
  const panels = {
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
    sketches: detailed ? [] : (plan?.animatic?.scenes ?? []),
    figureImages: plan?.figure_images ?? {},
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
  };
  return (
    <StudioScreen active="storyboard" projectId={document.project_id}>
      <ChangeBatchesProvider editor={editor} state={state} detailed={detailed}>
        <NarrationProvider
          root={editor.url}
          draftVersion={state.draft.version}
          saved={state.status === "saved" && !state.conflict}
          onRemoteDraft={onRemoteDraft}
        >
          <DraftNavigationGuard editor={editor} />
          <WorkspaceHeader
            editor={editor}
            state={state}
            document={document}
            tab={tab}
            panel={panel}
            onTab={setTab}
            onPanel={setPanel}
            locked={locked}
            busy={busy}
            plan={plan}
            planStatus={planStatus}
            scene={scene}
            chapter={chapter}
            sectionIndex={sectionIndex}
          >
            {(changeRequests) => (
              <WorkspacePanels panels={{ ...panels, changeRequests }} />
            )}
          </WorkspaceHeader>
        </NarrationProvider>
      </ChangeBatchesProvider>
    </StudioScreen>
  );
}

export function StoryboardPage() {
  const { projectId = "" } = useParams();
  return (
    <div className="storyboard-screen">
      <StoryboardSession key={projectId} project={projectId} />
    </div>
  );
}

function StoryboardSession({ project }: { project: string }) {
  const [retryVersion, setRetryVersion] = useState(0);
  const [intake, setIntake] = useState<IntakeView | null>(null);
  const [creating, setCreating] = useState(false);
  const [editor, setEditor] = useState<DraftEditor | null>(null);
  const [state, setState] = useState<EditorState | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (
      !project ||
      !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
        project,
      )
    ) {
      setError("Open the storyboard from a valid project.");
      return;
    }
    let cancelled = false;
    let controller: DraftEditor | null = null;
    const url = `/v1/projects/${project}`;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function loadDraft() {
      const draft = await request<Draft>(`${url}/draft`);
      if (cancelled) return;
      controller = new DraftEditor(url, draft, setState);
      setEditor(controller);
      setState(controller.state);
      setError("");
    }
    async function pollPlanning() {
      try {
        const view = await request<IntakeView>(`${url}/intake`);
        if (cancelled) return;
        setIntake(view);
        setError("");
        if (view.status !== "frozen") {
          setError("Complete the Prompt step before creating your storyboard.");
          return;
        }
        const status = view.planning_request?.status;
        if (["failed", "cancelled", "not_started"].includes(status ?? ""))
          return;
        if (status === "succeeded") {
          try {
            await loadDraft();
            return;
          } catch (reason) {
            if (!(reason instanceof ApiError && reason.status === 404))
              throw reason;
          }
        }
      } catch (reason) {
        if (cancelled) return;
        setError(
          reason instanceof Error
            ? reason.message
            : "Could not load storyboard progress.",
        );
        if (
          reason instanceof ApiError &&
          [401, 403, 404].includes(reason.status)
        )
          return;
      }
      if (!cancelled) timer = setTimeout(() => void pollPlanning(), 4000);
    }
    function refreshOperation() {
      if (controller) return;
      clearTimeout(timer);
      void pollPlanning();
    }
    window.addEventListener("menumotion:operation-control", refreshOperation);
    void loadDraft().catch((reason: unknown) => {
      if (cancelled) return;
      if (reason instanceof ApiError && reason.status === 404) {
        setCreating(true);
        void pollPlanning();
      } else {
        setError(
          reason instanceof Error ? reason.message : "Could not load draft.",
        );
      }
    });
    return () => {
      cancelled = true;
      window.removeEventListener(
        "menumotion:operation-control",
        refreshOperation,
      );
      clearTimeout(timer);
      controller?.dispose();
    };
  }, [project, retryVersion]);
  if (creating && !editor && project) {
    return (
      <StoryboardProgress
        project={project}
        view={intake}
        error={error}
        onRetry={async () => {
          const planning = intake?.planning_request;
          if (!planning?.id || !planning.can_retry)
            throw new Error("Reload planning progress before retrying.");
          const updated = await request<IntakeView>(
            `/v1/projects/${encodeURIComponent(project)}/intake/retry`,
            "POST",
            {
              planning_request_id: planning.id,
              retry_count: planning.retry_count ?? 0,
            },
          );
          setIntake(updated);
          setError("");
          setRetryVersion((value) => value + 1);
        }}
      />
    );
  }
  if (error)
    return (
      <main>
        <h1>Workspace unavailable</h1>
        <p role="alert">{error}</p>
        <p>
          A project needs an existing frozen plan before its draft can be
          edited.
        </p>
        <Link to={paths.projects}>Back to projects</Link>
      </main>
    );
  return editor && state ? (
    <Workspace
      editor={editor}
      state={state}
      onRemoteDraft={() => setRetryVersion((value) => value + 1)}
    />
  ) : (
    <main>
      <p role="status">Loading storyboard…</p>
    </main>
  );
}
