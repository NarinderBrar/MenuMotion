import {
  DURATION_STEP_S,
  durationText,
  isOutputMissing,
  MAX_DURATION_S,
  metadataText,
  MIN_DURATION_S,
  type CheckFormState,
  type IntakeReport,
  type OutputChoices,
} from "../check-logic.ts";

interface InstructionsFormProps {
  report: IntakeReport;
  form: CheckFormState;
  onChange: (updates: Partial<CheckFormState>) => void;
  disabled?: boolean | undefined;
  draftedFields: { video: boolean; lab: boolean };
  smartPromptBusy: "video" | "lab" | null;
  onSmartPrompt: (kind: "video" | "lab") => void;
}

const DURATION_OPTIONS = Array.from(
  { length: (MAX_DURATION_S - MIN_DURATION_S) / DURATION_STEP_S + 1 },
  (_, index) => MIN_DURATION_S + index * DURATION_STEP_S,
);

export function InstructionsForm({
  report,
  form,
  onChange,
  disabled = false,
  draftedFields,
  smartPromptBusy,
  onSmartPrompt,
}: InstructionsFormProps) {
  const showLegacyNotice = (report.issues || []).some(
    (issue) => issue.code === "multiple_instructions",
  );
  const meta = metadataText(report, form.duration_s);
  const durationConflict = report.issues?.find(
    (issue) => issue.code === "duration_conflict" && issue.field === "video",
  );

  function handleOutputToggle(key: keyof OutputChoices, checked: boolean) {
    onChange({
      outputs: {
        ...form.outputs,
        [key]: checked,
      },
    });
  }

  function getAriaProps(controlId: string) {
    const blockingIssue = (report.issues || []).find(
      (issue) =>
        issue.blocking &&
        (issue.field === controlId ||
          (controlId === "video" && issue.field === "instructions") ||
          (controlId === "lab" && issue.field === "instructions")),
    );
    if (!blockingIssue) return {};
    return {
      "aria-invalid": true as const,
      "aria-describedby": `issue-desc-${encodeURIComponent(blockingIssue.field)}-${blockingIssue.code}`,
    };
  }

  const isVideoMissing = isOutputMissing(
    "video",
    form.outputs,
    report,
    form.video,
  );
  const isLabMissing = isOutputMissing("lab", form.outputs, report, form.lab);

  return (
    <div className="instructions-form-content">
      {meta ? (
        <p id="metadata" className="meta-text">
          {meta}
        </p>
      ) : null}

      {showLegacyNotice ? (
        <p id="instructions" tabIndex={-1} className="notice-box">
          An accepted instructions file is required. To supply a missing file,
          upload a corrected ZIP into a new project.
        </p>
      ) : null}

      {/* Outputs and length are set on Preferences (owner, 2026-11-20) and shown in the
          project summary; the form keeps them for the saved corrections. */}
      {/* Textareas */}
      {form.outputs.video ? (
        <div className={`instruction-field ${isVideoMissing ? "missing" : ""}`}>
          <div className="field-label-row">
            <label htmlFor="video" className="field-label">
              Video prompt <span className="req-star">*</span>
              {isVideoMissing ? (
                <span className="missing-badge">(Required)</span>
              ) : null}
            </label>
            {!form.video.trim() && !disabled ? (
              <button
                type="button"
                className="prefill-suggestion-btn"
                aria-label="Smart Prompt for video instructions"
                disabled={smartPromptBusy !== null}
                onClick={() => onSmartPrompt("video")}
              >
                {smartPromptBusy === "video"
                  ? "Loading Smart Prompt…"
                  : "✨ Smart Prompt"}
              </button>
            ) : null}
          </div>
          <textarea
            id="video"
            rows={draftedFields.video ? 7 : 3}
            maxLength={50000}
            placeholder='Describe the video in a few sentences. For example: "Hook → Problem → Mechanism → Results", audience, focus areas, or a figure to animate.'
            value={form.video}
            disabled={disabled || smartPromptBusy === "video"}
            onChange={(e) => onChange({ video: e.target.value })}
            {...getAriaProps("video")}
          />
          {durationConflict ? (
            <p
              id="issue-desc-video-duration_conflict"
              className="notice-box"
              role="alert"
            >
              {durationConflict.message} Use “Edit preferences” to change the
              selected total, or revise the prompt above, then save your
              changes.
            </p>
          ) : null}
          {draftedFields.video && form.video.trim() ? (
            <p className="draft-note" role="note">
              ✨ Drafted by AI. Edit anything you like before creating the
              storyboard.
            </p>
          ) : null}
        </div>
      ) : null}

      {form.outputs.lab ? (
        <div className={`instruction-field ${isLabMissing ? "missing" : ""}`}>
          <div className="field-label-row">
            <label htmlFor="lab" className="field-label">
              Lab prompt <span className="req-star">*</span>
              {isLabMissing ? (
                <span className="missing-badge">(Required)</span>
              ) : null}
            </label>
            {!form.lab.trim() && !disabled ? (
              <button
                type="button"
                className="prefill-suggestion-btn"
                aria-label="Smart Prompt for lab instructions"
                disabled={smartPromptBusy !== null}
                onClick={() => onSmartPrompt("lab")}
              >
                {smartPromptBusy === "lab"
                  ? "Loading Smart Prompt…"
                  : "✨ Smart Prompt"}
              </button>
            ) : null}
          </div>
          <textarea
            id="lab"
            rows={draftedFields.lab ? 7 : 3}
            maxLength={50000}
            placeholder="Describe the interactive lab. For example: what the learner can change, what to observe, or key concepts to illustrate."
            value={form.lab}
            disabled={disabled || smartPromptBusy === "lab"}
            onChange={(e) => onChange({ lab: e.target.value })}
            {...getAriaProps("lab")}
          />
          {draftedFields.lab && form.lab.trim() ? (
            <p className="draft-note" role="note">
              ✨ Drafted by AI. Edit anything you like before creating the
              storyboard.
            </p>
          ) : null}
        </div>
      ) : null}

      {form.outputs.page ? (
        <div className="instruction-field">
          <label htmlFor="page" className="field-label">
            Page instructions
          </label>
          <textarea
            id="page"
            rows={2}
            maxLength={50000}
            placeholder="(Optional) Key points for a simple research page."
            value={form.page}
            disabled={disabled}
            onChange={(e) => onChange({ page: e.target.value })}
            {...getAriaProps("page")}
          />
        </div>
      ) : null}
    </div>
  );
}
