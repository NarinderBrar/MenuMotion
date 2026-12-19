import type { Issue } from "../../../packages/spec-types/src/generated.ts";

/** Plain-language wording for checks; authors are researchers, not developers. */
const PLAIN: Record<string, string> = {
  unsupported_without_reason:
    "This part has no chart or animation yet, and no note saying why.",
  unsupported_template:
    "This scene's animation style can't be made yet. It will show as a concept sketch for now.",
  unsupported_visual:
    "This scene's picture can't be made with the current tools.",
  unsupported_chapter:
    "This lab chapter has no interactive chart; it is explained in words.",
  unknown_chart: "This chapter points to a chart that doesn't exist.",
  unknown_column: "A chart uses a data column that isn't in your files.",
  unknown_filter_column:
    "A lab control uses a data column that isn't in your files.",
  unknown_evidence:
    "This part cites something that isn't in your paper or data.",
  unsourced_scene:
    "This scene isn't linked to anything in your paper or data yet.",
  unsourced_chapter:
    "This chapter isn't linked to anything in your paper or data yet.",
  wrong_evidence_kind: "A chart needs your data file, but it points to text.",
  invalid_preset: "A lab starting value is outside the allowed range.",
  invalid_bounds:
    "A lab control's range is not valid (its minimum is not below its maximum).",
  invalid_params: "Some settings of this scene are not valid.",
  assumed_parameter:
    "A lab value was assumed because your files don't give it.",
  insufficient_model_definition:
    "The lab shows your data instead of a live simulation: the paper doesn't give enough of the model to simulate it safely.",
  duration_mismatch:
    "The scene times don't add up to the video length you chose.",
  video_length: "The video is longer or shorter than the length you chose.",
  scene_count_mismatch: "The number of scenes doesn't match the plan.",
  label_conflict:
    "This part's label (recorded data, model output or illustration) doesn't match its source.",
  label_corrected: "We corrected this part's label to match its source.",
  duplicate_id: "Two parts have the same name inside the plan.",
  lab_without_data: "A lab was requested, but there is no data to explore.",
  lab_not_requested: "The plan has a lab, but you didn't ask for one.",
  lab_template_mode: "The lab type doesn't match its layout.",
};

/** "lab/chapters/5/..." -> "Lab · chapter 6" (1-based, as people count). */
export function issueWhere(path: string | null | undefined): string {
  if (!path) return "";
  const parts = path.replace(/^\//, "").split("/");
  const number = (value: string | undefined) =>
    value !== undefined && /^\d+$/.test(value) ? Number(value) + 1 : null;
  if (parts[0] === "storyboard" && parts[1] === "scenes") {
    const n = number(parts[2]);
    return n ? `Video · scene ${n}` : "Video";
  }
  if (parts[0] === "lab") {
    if (parts[1] === "chapters") {
      const n = number(parts[2]);
      return n ? `Lab · chapter ${n}` : "Lab";
    }
    if (parts[1] === "charts") {
      const n = number(parts[2]);
      return n ? `Lab · chart ${n}` : "Lab";
    }
    return "Lab";
  }
  if (parts[0] === "page") {
    const n = parts[1] === "sections" ? number(parts[2]) : null;
    return n ? `Page · section ${n}` : "Page";
  }
  return "";
}

export function issueText(issue: Issue): string {
  return PLAIN[issue.code] ?? issue.message;
}

/** The same check reported twice (draft and plan) is shown once. */
export function uniqueIssues(issues: Issue[]): Issue[] {
  const seen = new Set<string>();
  return issues.filter((issue) => {
    const key = `${issue.code}|${issue.field_path ?? ""}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}
