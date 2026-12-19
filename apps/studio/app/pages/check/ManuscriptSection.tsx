import { useState } from "react";
import { ManuscriptText } from "./ManuscriptText.tsx";
import { manuscriptStatusText, type PaperReading } from "../check-logic.ts";

/** Load the detailed manuscript text when the author first opens the section. */
export function ManuscriptSection({
  reading,
  project,
}: {
  reading: PaperReading | null | undefined;
  project: string;
}) {
  const [opened, setOpened] = useState(false);
  return (
    <details
      id="manuscript-details"
      className="compact-accordion manuscript-details"
      onToggle={(event) => {
        if (event.currentTarget.open) setOpened(true);
      }}
    >
      <summary className="accordion-summary">
        <span className="summary-title">
          <span className="clip-icon" aria-hidden="true">
            📄
          </span>
          <span>Manuscript</span>
          <span className="manuscript-status">
            {manuscriptStatusText(reading)}
          </span>
        </span>
        <span className="chevron-icon" aria-hidden="true">
          ∨
        </span>
      </summary>
      <div className="accordion-body">
        {opened && <ManuscriptText key={project} project={project} />}
      </div>
    </details>
  );
}
