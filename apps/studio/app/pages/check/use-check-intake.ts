import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { paths } from "../../routes.ts";
import { ApiError, request } from "../../api.ts";
import type { Preferences } from "../upload-logic.ts";
import {
  buildCorrectionsPayload,
  canStart,
  clampDuration,
  intakeStatusText,
  isPaperReadingActive,
  isOutputMissing,
  resolveOutputs,
  resolveNarration,
  shouldPollIntake,
  type CheckFormState,
  type IntakeCorrections,
  type IntakeReport,
  type IntakeView,
  type FigureTreatment,
  type SourceCorrections,
} from "../check-logic.ts";

export function createInitialForm(
  report?: IntakeReport | null,
  corrections?: IntakeCorrections | null,
): CheckFormState {
  const outputs = resolveOutputs(report, corrections);
  const duration_s = clampDuration(
    corrections?.duration_s ?? report?.video?.target_duration_s,
  );
  // Only author answers or uploaded instructions fill these boxes. Smart Prompt inserts AI drafts.
  const video = corrections?.video ?? report?.instructions?.video ?? "";
  const lab = corrections?.lab ?? report?.instructions?.lab ?? "";
  const page = corrections?.page ?? report?.instructions?.page ?? "";
  const sources = structuredClone(corrections?.sources ?? {});
  const figures: Record<string, FigureTreatment> = {};
  for (const figure of report?.figures ?? [])
    figures[figure.id] = figure.treatment;
  Object.assign(figures, corrections?.figures ?? {});
  for (const id of Object.keys(figures)) {
    if (figures[id] === "enhance") figures[id] = "original";
  }

  return {
    outputs,
    figures,
    narration: resolveNarration(report, corrections),
    duration_s,
    video,
    lab,
    page,
    sources,
  };
}

export function useCheckIntake(project: string | null) {
  const navigate = useNavigate();
  const [view, setView] = useState<IntakeView | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [smartPromptBusy, setSmartPromptBusy] = useState<
    "video" | "lab" | null
  >(null);
  const [draftedFields, setDraftedFields] = useState({
    video: false,
    lab: false,
  });
  const [statusOverride, setStatusOverride] = useState<string | null>(null);
  const [form, setForm] = useState<CheckFormState>(() =>
    createInitialForm(null, null),
  );

  const dirtyRef = useRef(false);
  const editRevisionRef = useRef<number | null>(null);
  const formRef = useRef(form);
  const stoppedRef = useRef(false);
  const figureSaveRef = useRef(false);

  useEffect(() => {
    dirtyRef.current = dirty;
  }, [dirty]);

  useEffect(() => {
    formRef.current = form;
  }, [form]);

  useEffect(() => {
    stoppedRef.current = false;
    return () => {
      stoppedRef.current = true;
    };
  }, []);

  const load = useCallback(
    async (isBackgroundPoll = false) => {
      if (!project || stoppedRef.current || figureSaveRef.current) return;

      try {
        const data = await request<IntakeView>(
          `/v1/projects/${project}/intake`,
        );
        if (stoppedRef.current || figureSaveRef.current) return;
        setView(data);
        if (dirtyRef.current) {
          if (!isBackgroundPoll)
            setStatusOverride(
              "Your answers are saved when you press Create storyboard.",
            );
          return;
        }
        setStatusOverride(null);
        setDirty(false);
        editRevisionRef.current = null;
        setForm(createInitialForm(data.report, data.corrections));
      } catch (error) {
        if (stoppedRef.current) return;
        const msg =
          error instanceof ApiError && typeof error.detail === "string"
            ? error.detail
            : error instanceof Error
              ? error.message
              : "Check the input and try again.";
        setStatusOverride(msg);
      }
    },
    [project],
  );

  useEffect(() => {
    if (project) {
      void load(false);
    }
  }, [project, load]);

  useEffect(() => {
    const refreshOperation = () => void load(true);
    window.addEventListener("menumotion:operation-control", refreshOperation);
    return () =>
      window.removeEventListener(
        "menumotion:operation-control",
        refreshOperation,
      );
  }, [load]);

  useEffect(() => {
    if (!project || saving || !shouldPollIntake(view)) {
      return;
    }

    const timer = setTimeout(() => {
      void load(true);
    }, 4000);

    return () => clearTimeout(timer);
  }, [project, dirty, saving, view, load]);

  function handleFormChange(updates: Partial<CheckFormState>) {
    if (!dirtyRef.current) editRevisionRef.current = view?.revision ?? null;
    dirtyRef.current = true;
    setDirty(true);
    setStatusOverride(null);
    setForm((prev) => ({
      ...prev,
      ...updates,
    }));
    if (updates.video === "" || updates.lab === "")
      setDraftedFields((previous) => ({
        ...previous,
        ...(updates.video === "" ? { video: false } : {}),
        ...(updates.lab === "" ? { lab: false } : {}),
      }));
  }

  async function handleSmartPrompt(kind: "video" | "lab") {
    if (
      !project ||
      !view ||
      view.status === "frozen" ||
      saving ||
      smartPromptBusy
    )
      return;
    if (formRef.current[kind].trim()) return;
    setSmartPromptBusy(kind);
    setStatusOverride(null);
    try {
      const latest = await request<IntakeView>(
        `/v1/projects/${project}/intake`,
      );
      if (stoppedRef.current) return;
      setView(latest);
      if (latest.status === "frozen" || formRef.current[kind].trim()) return;
      const text = latest.paper_reading?.brief?.instructions?.[kind];
      if (!text?.trim()) {
        // A failed reading never becomes ready by waiting: say so and offer a retry.
        setStatusOverride(
          latest.paper_reading?.status === "failed"
            ? "Reading the paper failed, so there is no AI suggestion yet. Press Retry reading, or enter instructions manually."
            : "The AI suggestion is not ready yet. Try Smart Prompt again shortly, or enter instructions manually.",
        );
        return;
      }
      if (!dirtyRef.current) editRevisionRef.current = latest.revision;
      dirtyRef.current = true;
      setDirty(true);
      setForm((previous) => ({ ...previous, [kind]: text }));
      setDraftedFields((previous) => ({ ...previous, [kind]: true }));
    } catch (error) {
      if (!stoppedRef.current)
        setStatusOverride(
          error instanceof Error
            ? error.message
            : "Could not load the Smart Prompt. Try again.",
        );
    } finally {
      if (!stoppedRef.current) setSmartPromptBusy(null);
    }
  }

  const [retryingReading, setRetryingReading] = useState(false);

  async function handleRetryReading() {
    if (!project || retryingReading) return;
    setRetryingReading(true);
    setStatusOverride(null);
    try {
      const latest = await request<IntakeView>(
        `/v1/projects/${project}/intake/paper-reading/retry`,
        "POST",
        {},
      );
      if (!stoppedRef.current) {
        setView(latest);
        setStatusOverride(
          "Reading the paper again. Parts already read are reused; Smart Prompt works once it finishes.",
        );
      }
    } catch (error) {
      if (!stoppedRef.current)
        setStatusOverride(
          error instanceof Error ? error.message : "Could not retry reading.",
        );
    } finally {
      if (!stoppedRef.current) setRetryingReading(false);
    }
  }

  async function handleFigureChange(id: string, treatment: FigureTreatment) {
    if (
      !project ||
      !view ||
      view.status !== "needs_input" ||
      saving ||
      figureSaveRef.current
    )
      return;
    figureSaveRef.current = true;
    setSaving(true);
    setStatusOverride("Saving figure choice…");
    const previous = formRef.current.figures ?? {};
    setForm((current) => ({
      ...current,
      figures: { ...current.figures, [id]: treatment },
    }));
    try {
      const updated = await request<IntakeView>(
        `/v1/projects/${project}/intake/figures`,
        "PATCH",
        {
          revision: view.revision,
          figure_id: id,
          treatment,
        },
      );
      if (stoppedRef.current) return;
      setView(updated);
      setStatusOverride(null);
      if (dirtyRef.current) {
        if (editRevisionRef.current === view.revision)
          editRevisionRef.current = updated.revision;
        setForm((current) => ({
          ...current,
          figures:
            createInitialForm(updated.report, updated.corrections).figures ??
            {},
        }));
      } else {
        setForm(createInitialForm(updated.report, updated.corrections));
      }
    } catch (error) {
      if (!stoppedRef.current) {
        setForm((current) => ({ ...current, figures: previous }));
        setStatusOverride(
          error instanceof Error
            ? error.message
            : "Could not save the figure choice. Try again.",
        );
      }
    } finally {
      figureSaveRef.current = false;
      if (!stoppedRef.current) setSaving(false);
    }
  }

  async function handleVideoPreferences(
    preferences: Preferences,
  ): Promise<boolean> {
    if (
      !project ||
      !view?.upload_id ||
      saving ||
      !view.video_preferences_pending
    )
      return false;
    setSaving(true);
    setStatusOverride(null);
    try {
      const updated = await request<IntakeView>(
        `/v1/projects/${project}/intake`,
        "POST",
        {
          upload_id: view.upload_id,
          preferences,
        },
      );
      if (stoppedRef.current) return false;
      setView(updated);
      setDirty(false);
      editRevisionRef.current = null;
      setForm(createInitialForm(updated.report, updated.corrections));
      return true;
    } catch (error) {
      if (!stoppedRef.current)
        setStatusOverride(
          error instanceof Error
            ? error.message
            : "Could not save preferences. Try again.",
        );
      return false;
    } finally {
      if (!stoppedRef.current) setSaving(false);
    }
  }

  function handleSourceChange(
    sourceId: string,
    updates: Partial<SourceCorrections>,
  ) {
    if (!dirtyRef.current) editRevisionRef.current = view?.revision ?? null;
    dirtyRef.current = true;
    setDirty(true);
    setStatusOverride(null);
    setForm((prev) => {
      const existing = prev.sources[sourceId] || {};
      return {
        ...prev,
        sources: {
          ...prev.sources,
          [sourceId]: {
            ...existing,
            ...updates,
          },
        },
      };
    });
  }

  /**
   * The one button on the check screen: save any answers, and if nothing is
   * left to answer, start round 1 (freeze the intake and hand it to planning).
   */
  async function handleStartRound1(event?: React.FormEvent) {
    event?.preventDefault();
    if (!project || !view || saving || figureSaveRef.current) return;

    if (view.status === "frozen") return;
    if (view.video_preferences_pending) return;
    if (isPaperReadingActive(view)) {
      setStatusOverride(
        "Your paper is still being read. Please wait for reading to finish.",
      );
      return;
    }

    if (view.data_reading === "running") {
      setStatusOverride(
        "AI is currently reading your files. Please wait a moment.",
      );
      return;
    }

    // Proactively guide the user if required inputs are missing
    const videoMissing = isOutputMissing(
      "video",
      form.outputs,
      view.report,
      form.video,
    );
    if (videoMissing) {
      setStatusOverride(
        "Please enter Video instructions before creating the storyboard.",
      );
      const videoEl = document.getElementById("video");
      if (videoEl) {
        videoEl.focus();
        videoEl.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return;
    }

    const labMissing = isOutputMissing(
      "lab",
      form.outputs,
      view.report,
      form.lab,
    );
    if (labMissing) {
      setStatusOverride(
        "Please enter Lab instructions or uncheck Interactive lab in Selected outputs.",
      );
      const labEl = document.getElementById("lab");
      if (labEl) {
        labEl.focus();
        labEl.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return;
    }

    const hasAmbiguousRole = (view.report?.files || []).some(
      (file) => !file.role && !file.role_suggestion,
    );
    if (hasAmbiguousRole) {
      setStatusOverride(
        "Please choose a role for all uploaded files before creating the storyboard.",
      );
      const filesDetails = document.getElementById(
        "files-details",
      ) as HTMLDetailsElement | null;
      if (filesDetails) {
        filesDetails.open = true;
        filesDetails.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      return;
    }

    const unsaved =
      dirty ||
      Boolean(
        view.report?.figures?.some((figure) => figure.treatment === "enhance"),
      );
    if (!canStart(view, unsaved)) {
      const blocking = (view.report?.issues || []).find(
        (issue) => issue.blocking,
      );
      if (blocking) {
        setStatusOverride(`Please resolve: ${blocking.message}`);
        return;
      }
    }

    setSaving(true);
    try {
      let current = view;
      if (unsaved) {
        current = await request<IntakeView>(
          `/v1/projects/${project}/intake`,
          "PATCH",
          {
            revision: editRevisionRef.current ?? view.revision,
            corrections: buildCorrectionsPayload(formRef.current, view.report),
          },
        );
        if (stoppedRef.current) return;
        setView(current);
        setDirty(false);
        dirtyRef.current = false;
        editRevisionRef.current = null;
        setForm(createInitialForm(current.report, current.corrections));
        if ((current.report.issues ?? []).some((issue) => issue.blocking)) {
          setStatusOverride(
            "Saved. A few questions still need an answer before round 1.",
          );
          return;
        }
      }
      const started = await request<IntakeView>(
        `/v1/projects/${project}/intake/start`,
        "POST",
        { revision: current.revision },
      );
      if (stoppedRef.current) return;
      setView(started);
      setStatusOverride(null);
      setForm(createInitialForm(started.report, started.corrections));
      void navigate(paths.storyboard(project));
    } catch (error) {
      if (stoppedRef.current) return;
      const msg =
        error instanceof ApiError && typeof error.detail === "string"
          ? error.detail
          : error instanceof Error
            ? error.message
            : "Check the input and try again.";
      setStatusOverride(msg);
    } finally {
      if (!stoppedRef.current) {
        setSaving(false);
      }
    }
  }

  async function handleReopen() {
    if (!project || !view?.can_reopen || saving) return;
    setSaving(true);
    try {
      const current = await request<IntakeView>(
        `/v1/projects/${project}/intake/reopen`,
        "POST",
        { revision: view.revision },
      );
      if (stoppedRef.current) return;
      setView(current);
      setForm(createInitialForm(current.report, current.corrections));
      setDirty(false);
      dirtyRef.current = false;
      editRevisionRef.current = null;
      setStatusOverride(null);
      window.dispatchEvent(new Event("menumotion:operation-control"));
    } catch (error) {
      if (!stoppedRef.current)
        setStatusOverride(
          error instanceof Error ? error.message : "Could not reopen inputs.",
        );
    } finally {
      if (!stoppedRef.current) setSaving(false);
    }
  }

  /** Edit preferences again; the prompts are redrafted on the next Continue. */
  async function handleReopenPreferences() {
    if (!project || !view || view.status !== "needs_input" || saving) return;
    setSaving(true);
    try {
      const current = await request<IntakeView>(
        `/v1/projects/${project}/intake/preferences/reopen`,
        "POST",
        { revision: view.revision },
      );
      if (stoppedRef.current) return;
      setView(current);
      setStatusOverride(null);
    } catch (error) {
      if (!stoppedRef.current)
        setStatusOverride(
          error instanceof Error
            ? error.message
            : "Could not reopen preferences.",
        );
    } finally {
      if (!stoppedRef.current) setSaving(false);
    }
  }

  const frozen = view?.status === "frozen";
  const displayStatus = !project
    ? "Open intake from a verified project upload."
    : (statusOverride ?? intakeStatusText(view, dirty));
  const startEnabled = !frozen && !saving && view?.data_reading !== "running";

  return {
    view,
    dirty,
    saving,
    frozen,
    displayStatus,
    statusOverride,
    smartPromptBusy,
    draftedFields,
    startEnabled,
    form,
    load,
    handleFormChange,
    handleSmartPrompt,
    handleRetryReading,
    retryingReading,
    handleVideoPreferences,
    handleFigureChange,
    handleSourceChange,
    handleStartRound1,
    handleReopen,
    handleReopenPreferences,
  };
}
