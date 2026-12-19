import type { IntakeStep } from "../../app/pages/check-logic.ts";
import "./progress-timeline.css";

export function ProgressTimeline({ steps }: { steps: IntakeStep[] }) {
  return (
    <nav className="intake-stepper-wrap" aria-label="Progress">
      <ol className="intake-stepper">
        {steps.map((step, idx) => (
          <li key={step.label} className={`stepper-item ${step.state}`}>
            {idx > 0 && (
              <div className="stepper-track-line" aria-hidden="true" />
            )}
            <div className="stepper-node-col">
              <div className="stepper-circle" aria-hidden="true">
                {step.state === "done" ? (
                  <span className="check-glyph">✓</span>
                ) : step.state === "failed" ? (
                  <span className="fail-glyph">!</span>
                ) : step.state === "active" ? (
                  <span className="active-dot" />
                ) : null}
              </div>
              <span className="stepper-label">{step.label}</span>
            </div>
            <span className="visually-hidden">
              {step.state === "done"
                ? " (done)"
                : step.state === "active"
                  ? " (in progress)"
                  : step.state === "failed"
                    ? " (stopped)"
                    : " (not started)"}
            </span>
          </li>
        ))}
      </ol>
    </nav>
  );
}
