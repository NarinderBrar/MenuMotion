import { useNavigate, useParams } from "react-router";
import { ProjectBar } from "../../workspace/components/StudioNav.tsx";
import { LiveStatus } from "../../workspace/components/LiveStatus.tsx";
import { WorkflowHeader, WorkflowPage } from "../WorkflowLayout.tsx";
import { StudioScreen } from "../StudioScreen.tsx";
import { paths } from "../routes.ts";
import { isValidProjectId, shouldPollIntake } from "./check-logic.ts";
import { FiguresSection } from "./check/FiguresSection.tsx";
import { IntakeProgress } from "./check/IntakeProgress.tsx";
import { PreferencesSummary } from "./check/PreferencesSummary.tsx";
import { useCheckIntake } from "./check/use-check-intake.ts";
import { useProjectTitle } from "./Check.tsx";
import { ResearchVideoPreferencesForm } from "./ResearchVideoPreferences.tsx";
import "./check.css";
import "./upload.css";

/**
 * Preferences (owner, 2026-11-20): one step after ingestion holding outputs, length,
 * audience, look, narration (mode and voice), sections and figure choices. The AI
 * reads the paper and drafts the prompts only after Continue, so the prompts always
 * match these choices. Read-only once submitted; "Edit preferences" reopens it until
 * the storyboard is created.
 */
export function PreferencesPage() {
  const { projectId } = useParams();
  const project = isValidProjectId(projectId) ? projectId! : null;
  const navigate = useNavigate();
  const {
    view,
    saving,
    frozen,
    displayStatus,
    form,
    handleVideoPreferences,
    handleFigureChange,
    handleReopenPreferences,
  } = useCheckIntake(project);
  const title = useProjectTitle(project);
  const pending = Boolean(view?.video_preferences_pending);
  const ready = view?.status === "needs_input";
  const figures = view?.report?.figures ?? [];
  const editable = ready && !frozen && !pending;

  const figureList =
    project && view && figures.length ? (
      <FiguresSection
        project={project}
        figures={figures}
        choices={form.figures ?? {}}
        disabled={saving || !ready}
        frozen={!pending || frozen}
        open
        hint={
          pending
            ? "Choose how each figure appears in the video. Excluded figures are kept for the lab and page only."
            : "Figure choices for this project. Edit preferences to change them."
        }
        onChange={(id, treatment) => void handleFigureChange(id, treatment)}
      />
    ) : project && view && ready ? (
      <p className="manuscript-empty">
        No figure images were extracted from the manuscript.
      </p>
    ) : (
      <p className="manuscript-empty">
        Figures appear here once the files are checked.
      </p>
    );

  return (
    <StudioScreen active="preferences" projectId={project}>
      <ProjectBar
        title={title}
        meta={
          pending
            ? "Preferences · Choose, then continue"
            : "Preferences · Saved"
        }
        projectId={project}
        activeSection="preferences"
      />
      <WorkflowPage>
        <WorkflowHeader
          title="Video preferences"
          subtitle={
            pending
              ? "Choose your outputs, look, narration, sections and figures. AI reads the paper and drafts the prompts after you continue."
              : "These choices shaped the drafted prompts. Edit them to redraft the prompts before creating the storyboard."
          }
        >
          <div className="check-intake-progress">
            <IntakeProgress view={view} />
          </div>
          {displayStatus ? (
            <LiveStatus
              id="preferences-status"
              className="check-intake-status"
              text={displayStatus}
              busy={saving || shouldPollIntake(view)}
            />
          ) : null}
        </WorkflowHeader>

        {view && pending ? (
          <ResearchVideoPreferencesForm
            initial={view.preferences}
            busy={saving}
            ready={ready}
            figures={figureList}
            onContinue={(preferences) =>
              void handleVideoPreferences(preferences).then((saved) => {
                if (saved && project) void navigate(paths.check(project));
              })
            }
          />
        ) : view ? (
          <div className="preferences-readonly">
            <PreferencesSummary
              durationSeconds={view.duration_resolution?.target_seconds}
              preferences={view.preferences}
              project={project}
              editable={false}
            />
            <section className="pref-card wide" aria-label="Figures">
              <h2>Figures</h2>
              {figureList}
            </section>
            <div className="pref-actions">
              {editable ? (
                <button
                  type="button"
                  className="secondary"
                  disabled={saving}
                  onClick={() => void handleReopenPreferences()}
                >
                  Edit preferences
                </button>
              ) : null}
              {project ? (
                <button
                  type="button"
                  className="primary-cta"
                  onClick={() => void navigate(paths.check(project))}
                >
                  Open Prompt →
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
      </WorkflowPage>
    </StudioScreen>
  );
}
