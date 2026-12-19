import { useState } from "react";
import type { ExtractedFigure, FigureTreatment } from "../check-logic.ts";
import { FigureTreatmentPicker } from "../../components/FigureTreatmentPicker.tsx";

interface Props {
  project: string;
  figures: ExtractedFigure[];
  choices: Record<string, FigureTreatment>;
  disabled: boolean;
  frozen: boolean;
  /** Replaces the default hint, e.g. "Change figures in Preferences" on the Prompt page. */
  hint?: string;
  /** Start expanded (Preferences page). */
  open?: boolean;
  onChange: (id: string, treatment: FigureTreatment) => void;
}

export function FiguresSection({
  project,
  figures,
  choices,
  disabled,
  frozen,
  hint,
  open,
  onChange,
}: Props) {
  return (
    <details
      id="figures-details"
      className="compact-accordion figures-details"
      open={open}
    >
      <summary className="accordion-summary">
        <span className="summary-title">
          <span aria-hidden="true">▧</span>
          <span>Figures ({figures.length})</span>
        </span>
        <span className="chevron-icon" aria-hidden="true">
          ∨
        </span>
      </summary>
      <div className="accordion-body">
        <p className="figures-hint">
          {hint ??
            (frozen
              ? "Figure choices are locked for this storyboard."
              : "Choose how each extracted figure appears in your video. Choices save automatically.")}
        </p>
        {figures.length ? (
          <ul className="extracted-figures" aria-label="Extracted figures">
            {figures.map((figure) => {
              const storedTreatment = choices[figure.id] ?? figure.treatment;
              const treatment =
                storedTreatment === "enhance" ? "original" : storedTreatment;
              return (
                <li
                  key={figure.id}
                  className={`extracted-figure${treatment === "exclude" ? " excluded" : ""}`}
                >
                  <FigureThumbnail project={project} figure={figure} />
                  <div className="extracted-figure-content">
                    <h3>{figure.label}</h3>
                    <p className="figure-caption">{figure.caption}</p>
                    <p className="figure-provenance">
                      {figure.path} ·{" "}
                      {figure.pages.length > 1 ? "Pages" : "Page"}{" "}
                      {figure.pages.join(", ")}
                    </p>
                    <FigureTreatmentPicker
                      id={`treatment-${figure.id}`}
                      label={`Video treatment for ${figure.label} on page ${figure.page}`}
                      value={treatment}
                      disabled={disabled || frozen}
                      onChange={(next) => onChange(figure.id, next)}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="manuscript-empty">
            No figure images were extracted from the manuscript.
          </p>
        )}
      </div>
    </details>
  );
}

function FigureThumbnail({
  project,
  figure,
}: {
  project: string;
  figure: ExtractedFigure;
}) {
  const [failed, setFailed] = useState(false);
  return failed ? (
    <span className="figure-thumbnail figure-thumbnail-empty">
      Preview unavailable
    </span>
  ) : (
    <a
      className="figure-thumbnail"
      href={`/v1/projects/${encodeURIComponent(project)}/figures/${encodeURIComponent(figure.artifact_id)}`}
      target="_blank"
      rel="noreferrer"
      aria-label={`Open original ${figure.label} on page ${figure.page}`}
    >
      <img
        src={`/v1/projects/${encodeURIComponent(project)}/figures/${encodeURIComponent(figure.artifact_id)}`}
        alt={`${figure.label}, extracted from page ${figure.page}`}
        loading="lazy"
        onError={() => setFailed(true)}
      />
    </a>
  );
}
