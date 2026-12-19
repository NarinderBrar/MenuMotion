import {
  intakeSteps,
  isPaperReadingActive,
  type IntakeView,
} from "../check-logic.ts";
import { ProgressTimeline } from "../../../workspace/components/ProgressTimeline.tsx";

export function IntakeProgress({ view }: { view: IntakeView | null }) {
  if (!view) return null;
  const reading = view.paper_reading;
  return (
    <>
      <ProgressTimeline steps={intakeSteps(view)} />
      {isPaperReadingActive(view) && (
        <progress
          className="paper-reading-progress"
          aria-label="Paper reading progress"
          max={reading?.total || 1}
          {...(reading?.total
            ? { value: Math.min(reading.completed, reading.total) }
            : {})}
        />
      )}
    </>
  );
}
