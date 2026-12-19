import { useEffect, useId, useState } from "react";
import type {
  LabSpec,
  Parameter,
} from "../../../packages/spec-types/src/generated.ts";
import {
  addChapter,
  availableCharts,
  boundsLocked,
  labGenerationSummary,
  availableParams,
  convertChapter,
  deleteChapter,
  reorderChapters,
  selectChapterChart,
  setAssumptions,
  setBounds,
  unsupportedChapter,
  updateChapter,
} from "./lab-storyboard.ts";
import type { ChapterEdit, Evidence } from "./lab-storyboard.ts";
import { LABEL_TEXT } from "./lab-thumbnails.ts";

type Props = {
  lab: LabSpec;
  evidence: Evidence;
  selectedId: string;
  onChange: (lab: LabSpec) => void;
};

export function LabChapterRail({
  lab,
  evidence,
  selectedId,
  onChange,
  onSelect,
  onPreview,
  locked,
}: Props & {
  onSelect: (id: string) => void;
  onPreview: (id: string) => void;
  locked: boolean;
}) {
  return (
    <div className="lab-storyboard">
      <button
        disabled={locked}
        onClick={() => {
          const added = addChapter(
            lab,
            evidence,
            `chapter-${crypto.randomUUID()}`,
          );
          onChange(added.lab);
          onSelect(added.id);
        }}
      >
        Add chapter
      </button>
      <p className="hint">
        Alt + ↑ / ↓ on a chapter moves it. All chapters may be deleted.
      </p>
      <ol className="scene-list" aria-label="Lab chapter summaries">
        {lab.chapters.map((chapter, index) => {
          const unsupported = unsupportedChapter(lab, chapter, evidence);
          const chart = availableCharts(lab, evidence).find(
            (item) => item.id === chapter.chart,
          );
          const params = availableParams(lab, chapter.chart, evidence);
          return (
            <li
              key={chapter.id}
              data-chapter-id={chapter.id}
              className={chapter.id === selectedId ? "selected" : ""}
            >
              <button
                className="item-select"
                aria-pressed={chapter.id === selectedId}
                onClick={() => onSelect(chapter.id)}
                onKeyDown={(event) => {
                  if (
                    !event.altKey ||
                    !["ArrowUp", "ArrowDown"].includes(event.key)
                  )
                    return;
                  event.preventDefault();
                  const to = index + (event.key === "ArrowUp" ? -1 : 1);
                  if (!locked && to >= 0 && to < lab.chapters.length)
                    onChange(reorderChapters(lab, index, to));
                }}
              >
                <span>
                  {index + 1} · {chapter.title}
                </span>
                <small>{LABEL_TEXT[chapter.evidence_label]}</small>
              </button>
              <p>Chart: {chart?.title ?? "Unsupported"}</p>
              <p>
                Controls:{" "}
                {chapter.visible_controls
                  .filter((id) => params.some((param) => param.id === id))
                  .join(", ") || "None"}
              </p>
              <p>{chapter.takeaway}</p>
              {unsupported && (
                <p className="lab-unsupported">
                  Unsupported: {unsupported.reason}
                  <br />
                  Alternative: {unsupported.alternative}
                </p>
              )}
              <div className="reorder-actions">
                <button
                  className="secondary"
                  disabled={!!unsupported}
                  aria-label={`Preview ${chapter.title}`}
                  onClick={() => onPreview(chapter.id)}
                >
                  Preview
                </button>
                <button
                  disabled={locked || index === 0}
                  aria-label={`Move chapter ${index + 1} up`}
                  onClick={() =>
                    onChange(reorderChapters(lab, index, index - 1))
                  }
                >
                  ↑
                </button>
                <button
                  disabled={locked || index === lab.chapters.length - 1}
                  aria-label={`Move chapter ${index + 1} down`}
                  onClick={() =>
                    onChange(reorderChapters(lab, index, index + 1))
                  }
                >
                  ↓
                </button>
                <button
                  disabled={locked}
                  aria-label={`Delete chapter ${index + 1}`}
                  onClick={() => {
                    const next = deleteChapter(lab, chapter.id);
                    onChange(next);
                    if (chapter.id === selectedId)
                      onSelect(
                        next.chapters[Math.min(index, next.chapters.length - 1)]
                          ?.id ?? "",
                      );
                  }}
                >
                  Delete
                </button>
              </div>
            </li>
          );
        })}
      </ol>
      {!lab.chapters.length && <p>No chapters. Add a chapter to begin.</p>}
    </div>
  );
}

/** Keep empty/intermediate input local; never autosave an invalid contract string. */
function Text({
  label,
  value,
  onChange,
  multiline = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
}) {
  const id = useId();
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const props = {
    id,
    value: text,
    "aria-invalid": !text.trim(),
    onChange: (
      event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>,
    ) => {
      setText(event.target.value);
      if (event.target.value.trim()) onChange(event.target.value);
    },
  };
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {multiline ? <textarea {...props} rows={3} /> : <input {...props} />}
      {!text.trim() && (
        <p role="alert">Enter text before this field can be saved.</p>
      )}
    </div>
  );
}

function Bounds({
  param,
  onApply,
}: {
  param: Parameter;
  onApply: (bounds: Pick<Parameter, "min" | "default" | "max">) => void;
}) {
  const [values, setValues] = useState({
    min: String(param.min),
    default: String(param.default),
    max: String(param.max),
  });
  const id = useId();
  useEffect(
    () =>
      setValues({
        min: String(param.min),
        default: String(param.default),
        max: String(param.max),
      }),
    [param.min, param.default, param.max],
  );
  return (
    <fieldset className="lab-bounds">
      <legend>
        {param.label} ({param.id}) · {param.unit}
      </legend>
      {(["min", "default", "max"] as const).map((key) => (
        <div className="field" key={key}>
          <label htmlFor={`${id}-${key}`}>
            {param.id} {key}
          </label>
          <input
            id={`${id}-${key}`}
            type="number"
            step="any"
            value={values[key]}
            onChange={(event) =>
              setValues({ ...values, [key]: event.target.value })
            }
          />
        </div>
      ))}
      <button
        disabled={Object.values(values).some((text) => !text.trim())}
        onClick={() =>
          onApply({
            min: Number(values.min),
            default: Number(values.default),
            max: Number(values.max),
          })
        }
      >
        Apply bounds for {param.id}
      </button>
      <p className="hint">
        min &lt; default &lt; max; all chapter presets must remain inside.{" "}
        {param.assumed ? "Assumed parameter." : `Source: ${param.source}`}
      </p>
    </fieldset>
  );
}

function Preset({
  id,
  value,
  min,
  max,
  onChange,
}: {
  id: string;
  value: number;
  min: number;
  max: number;
  onChange: (value: number) => void;
}) {
  const inputId = useId();
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const valid =
    text.trim() !== "" &&
    Number.isFinite(Number(text)) &&
    Number(text) >= min &&
    Number(text) <= max;
  return (
    <div className="field">
      <label htmlFor={inputId}>Preset {id}</label>
      <input
        id={inputId}
        type="number"
        step="any"
        min={min}
        max={max}
        value={text}
        aria-invalid={!valid}
        onChange={(event) => {
          const raw = event.target.value;
          setText(raw);
          const number = Number(raw);
          if (
            raw.trim() &&
            Number.isFinite(number) &&
            number >= min &&
            number <= max
          )
            onChange(number);
        }}
      />
      {!valid && (
        <p role="alert">
          Enter a number from {min} to {max}. This value has not been saved.
        </p>
      )}
    </div>
  );
}

export function LabStoryboard({ lab, evidence, selectedId, onChange }: Props) {
  const [error, setError] = useState("");
  const chapter =
    lab.chapters.find((item) => item.id === selectedId) ?? lab.chapters[0];
  const charts = availableCharts(lab, evidence);
  const params = availableParams(lab, chapter?.chart ?? null, evidence);
  const unsupported = chapter && unsupportedChapter(lab, chapter, evidence);
  const chartSelectId = useId();
  const apply = (operation: () => LabSpec) => {
    try {
      const next = operation();
      onChange(next);
      setError("");
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Edit is invalid.");
    }
  };
  const edit = (change: ChapterEdit) => {
    if (chapter) apply(() => updateChapter(lab, chapter.id, change, evidence));
  };
  return (
    <div className="lab-storyboard">
      <h2>Lab inspector</h2>
      {error && <p role="alert">{error}</p>}
      {chapter ? (
        <section key={chapter.id} aria-label="Chapter inspector">
          <Text
            label="Chapter title"
            value={chapter.title}
            onChange={(title) => edit({ title })}
          />
          <Text
            label="Viewer goal"
            value={chapter.viewer_goal}
            multiline
            onChange={(viewer_goal) => edit({ viewer_goal })}
          />
          {unsupported && (
            <div className="lab-unsupported" role="status">
              <h3>Unsupported chapter</h3>
              <p>{unsupported.reason}</p>
              <p>Suggested alternative: {unsupported.alternative}</p>
              {charts[0] ? (
                <button
                  onClick={() =>
                    apply(() =>
                      convertChapter(lab, chapter.id, charts[0]!.id, evidence),
                    )
                  }
                >
                  Use data-explorer alternative
                </button>
              ) : (
                <p>
                  No buildable chart is available in this lab. A data-explorer
                  alternative needs an existing dataset chart.
                </p>
              )}
            </div>
          )}
          <div className="field">
            <label htmlFor={chartSelectId}>Chapter chart</label>
            <select
              id={chartSelectId}
              value={unsupported ? "" : (chapter.chart ?? "")}
              disabled={!charts.length}
              onChange={(event) =>
                apply(() =>
                  selectChapterChart(
                    lab,
                    chapter.id,
                    event.target.value,
                    evidence,
                  ),
                )
              }
            >
              {unsupported && (
                <option value="" disabled>
                  Unsupported — choose an existing chart
                </option>
              )}
              {charts.map((chart) => (
                <option key={chart.id} value={chart.id}>
                  {chart.title} ({chart.id})
                </option>
              ))}
            </select>
          </div>
          <fieldset>
            <legend>Visible controls and presets</legend>
            {params.map((param) => (
              <div key={param.id} className="lab-control">
                <label>
                  <input
                    type="checkbox"
                    checked={chapter.visible_controls.includes(param.id)}
                    onChange={(event) =>
                      edit({
                        visible_controls: event.target.checked
                          ? [...chapter.visible_controls, param.id]
                          : chapter.visible_controls.filter(
                              (id) => id !== param.id,
                            ),
                      })
                    }
                  />{" "}
                  Show {param.label} ({param.id})
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={Object.hasOwn(chapter.preset, param.id)}
                    onChange={(event) => {
                      const preset = { ...chapter.preset };
                      if (event.target.checked)
                        preset[param.id] = param.default;
                      else delete preset[param.id];
                      edit({ preset });
                    }}
                  />{" "}
                  Override default for {param.id}
                </label>
                {Object.hasOwn(chapter.preset, param.id) && (
                  <Preset
                    id={param.id}
                    value={chapter.preset[param.id]!}
                    min={param.min}
                    max={param.max}
                    onChange={(value) =>
                      edit({ preset: { ...chapter.preset, [param.id]: value } })
                    }
                  />
                )}
              </div>
            ))}
            {!params.length && (
              <p>No existing parameters apply to this chapter’s chart.</p>
            )}
          </fieldset>
          <Text
            label="Takeaway"
            value={chapter.takeaway}
            multiline
            onChange={(takeaway) => edit({ takeaway })}
          />
          <p>
            Evidence label:{" "}
            <span className="badge">{LABEL_TEXT[chapter.evidence_label]}</span>{" "}
            · Derived from the chart dataset; unsupported chapters are
            illustrations.
          </p>
          <fieldset>
            <legend>Chapter sources</legend>
            {evidence.items.map((item) => (
              <label className="lab-source" key={item.id}>
                <input
                  type="checkbox"
                  checked={chapter.sources.some(
                    (source) => source.evidence_id === item.id,
                  )}
                  onChange={(event) =>
                    edit({
                      sources: event.target.checked
                        ? [
                            ...chapter.sources,
                            { evidence_id: item.id, anchor: item.source },
                          ]
                        : chapter.sources.filter(
                            (source) => source.evidence_id !== item.id,
                          ),
                    })
                  }
                />
                {item.id} ·{" "}
                {"description" in item
                  ? item.description
                  : "statement" in item
                    ? item.statement
                    : "caption" in item
                      ? item.caption
                      : item.expression}
              </label>
            ))}
            <p className="hint">
              Source quotes, anchors and unresolved issues appear in the
              Evidence panel.
            </p>
          </fieldset>
          {(chapter.unresolved ?? []).map((issue, index) => (
            <p key={index}>
              {issue.code}: {issue.message}
            </p>
          ))}
        </section>
      ) : (
        <p>No chapter selected.</p>
      )}
      <LabGeneration lab={lab} />
      <section aria-label="Lab settings">
        <h3>Lab settings</h3>
        <p>
          Mode: <output>{lab.mode}</output>
        </p>
        <p>
          Template: <output>{lab.template}</output>
        </p>
        <p className="hint">
          Mode and template are read-only. The catalog provides no verified
          equivalent switch for this draft; simulation templates require a
          reviewed model.
        </p>
        <h4>Parameter bounds</h4>
        {boundsLocked(lab) ? (
          <>
            <p className="hint">
              Bounds come from the cited evidence. The generated module and its
              reference checks used these exact values; regenerate the lab to
              change them.
            </p>
            <ul>
              {lab.params.map((param) => (
                <li key={param.id}>
                  {param.label}: {param.min} to {param.max} {param.unit}
                  {param.assumed ? " (assumed, fixed)" : ""}
                </li>
              ))}
            </ul>
          </>
        ) : (
          lab.params.map((param) => (
            <Bounds
              key={param.id}
              param={param}
              onApply={(bounds) =>
                apply(() => setBounds(lab, param.id, bounds))
              }
            />
          ))
        )}
        {!lab.params.length && <p>No parameters in this lab.</p>}
        <h4>Assumptions</h4>
        {lab.assumptions.map((assumption, index) => (
          <div key={index}>
            <Text
              label={`Assumption ${index + 1}`}
              value={assumption}
              multiline
              onChange={(text) =>
                apply(() =>
                  setAssumptions(
                    lab,
                    lab.assumptions.map((item, position) =>
                      position === index ? text : item,
                    ),
                  ),
                )
              }
            />
            <button
              aria-label={`Delete assumption ${index + 1}`}
              onClick={() =>
                apply(() =>
                  setAssumptions(
                    lab,
                    lab.assumptions.filter((_, position) => position !== index),
                  ),
                )
              }
            >
              Delete assumption
            </button>
          </div>
        ))}
        <button
          onClick={() =>
            apply(() =>
              setAssumptions(lab, [
                ...lab.assumptions,
                "Describe an assumption.",
              ]),
            )
          }
        >
          Add assumption
        </button>
        <h4>Existing charts</h4>
        {lab.charts.map((chart) => (
          <article className="source-card" key={chart.id}>
            <Text
              label={`Chart title (${chart.id})`}
              value={chart.title}
              onChange={(title) =>
                onChange({
                  ...lab,
                  charts: lab.charts.map((item) =>
                    item.id === chart.id ? { ...item, title } : item,
                  ),
                })
              }
            />
            <p>
              {chart.id} · Dataset {chart.dataset_id}
            </p>
            <p>
              X: {chart.x} · Y: {chart.y.join(", ")}
            </p>
          </article>
        ))}
      </section>
    </div>
  );
}

function LabGeneration({ lab }: { lab: LabSpec }) {
  const summary = labGenerationSummary(lab);
  if (!summary) return null;
  return (
    <section aria-label="Lab generation">
      <h3>{summary.heading}</h3>
      {summary.lines.map((line, index) => (
        <p key={index}>{line}</p>
      ))}
      {!!summary.outputs.length && (
        <>
          <h4>Locked model outputs</h4>
          <ul>
            {summary.outputs.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </>
      )}
      {!!summary.history.length && (
        <details>
          <summary>Generation checks</summary>
          <ul>
            {summary.history.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
