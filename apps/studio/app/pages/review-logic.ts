// Final review helpers (plan 5.2/5.3). No React, no DOM.

export interface ReviewScene {
  id: string;
  title: string;
  evidence_label: string;
  start: number;
  end: number;
  narration: string;
  accepted: boolean;
  accepted_by: string | null;
  comment: string | null;
}

export interface FinalReview {
  project_status: string;
  candidate: {
    id: string;
    revision: number;
    video_url: string;
    ai_voice: boolean;
    quality?: "preview" | "final";
  };
  scenes: ReviewScene[];
  blocking_issues: { code: string; message: string }[];
  all_accepted: boolean;
  final_approval: { by: string; at: string } | null;
}

export function clock(seconds: number): string {
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

export function reviewSummary(review: FinalReview): string {
  if (review.candidate.quality === "preview")
    return "Preview ready. Review the scenes, then render final quality.";
  if (review.final_approval)
    return `Approved by ${review.final_approval.by}. Publishing is the next step (coming soon).`;
  const done = review.scenes.filter((scene) => scene.accepted).length;
  if (review.blocking_issues.length)
    return "Some problems must be fixed before you can approve the final version.";
  if (done === review.scenes.length)
    return "Every scene is accepted. You can approve the final version.";
  return `${done} of ${review.scenes.length} scenes accepted`;
}

export function canApprove(review: FinalReview): boolean {
  return (
    review.project_status === "final_review" &&
    review.candidate.quality !== "preview" &&
    review.all_accepted &&
    review.blocking_issues.length === 0 &&
    review.final_approval === null
  );
}
