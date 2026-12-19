import { useEffect, useState, type ReactNode } from "react";
import { request } from "../api.ts";
import type { Preferences, ResearchVideoPreferences } from "./upload-logic.ts";

// The Preferences step (owner, 2026-11-20): every choice the AI needs before it drafts
// the prompts, in labelled sections. Segmented buttons for 2-4 options, dropdowns for
// long lists, checkboxes for sections, and one Continue button.

const audiences = [
  ["researchers", "Researchers"],
  ["students", "Students"],
  ["general", "General public"],
  ["industry", "Industry"],
] as const;
const narrationOptions = [
  ["ai", "AI voice"],
  ["uploaded", "My own voice"],
  ["silent", "Captions only"],
] as const;
const looks = [
  ["surprise", "Surprise me"],
  ["light", "Light"],
  ["dark", "Dark"],
  ["paper", "Match the paper"],
] as const;
const moods = [
  ["any", "Any"],
  ["warm", "Warm"],
  ["cool", "Cool"],
  ["muted", "Muted"],
  ["vivid", "Vivid"],
] as const;
const sections = [
  "Introduction",
  "Research gap",
  "Objectives",
  "Methodology",
  "Results",
  "Discussion",
  "Limitations",
  "Conclusion",
  "Future work",
  "References",
];
const defaultSections = [
  "Introduction",
  "Research gap",
  "Methodology",
  "Results",
  "Discussion",
  "Conclusion",
];
const lengths = [60, 120, 180, 300, 480];

interface Props {
  initial: Preferences | undefined;
  busy: boolean;
  /** False while files are still being checked: choices can be made, not submitted. */
  ready?: boolean;
  /** The figure choices, shown as their own section (Preferences page). */
  figures?: ReactNode;
  onContinue: (preferences: Preferences) => void;
}

function Segmented<T extends string>({
  label,
  name,
  value,
  options,
  disabled,
  onChange,
}: {
  label: string;
  name: string;
  value: T;
  options: readonly (readonly [T, string])[];
  disabled: boolean;
  onChange: (value: T) => void;
}) {
  return (
    <div className="pref-field">
      <span className="pref-label" id={`${name}-label`}>
        {label}
      </span>
      <div
        className="segmented"
        role="radiogroup"
        aria-labelledby={`${name}-label`}
      >
        {options.map(([option, text]) => (
          <button
            type="button"
            key={option}
            role="radio"
            aria-checked={value === option}
            className={`segment${value === option ? " active" : ""}`}
            disabled={disabled}
            onClick={() => onChange(option)}
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

export function ResearchVideoPreferencesForm({
  initial,
  busy,
  ready = true,
  figures,
  onContinue,
}: Props) {
  const [choices, setChoices] = useState<ResearchVideoPreferences>({
    audience: "researchers",
    technical_detail: "balanced",
    narration: "ai",
    sections: defaultSections,
    voice: "af_heart",
    look: "surprise",
    colour_mood: "any",
    ...(initial?.research_video ?? {}),
  });
  const [duration, setDuration] = useState(
    initial?.research_video ? initial.duration_seconds : 300,
  );
  const [productionStyle, setProductionStyle] = useState<"basic" | "detailed">(
    initial?.production_style ?? "basic",
  );
  const [outputs, setOutputs] = useState({
    video: initial?.include_video ?? true,
    lab: initial?.include_lab ?? true,
    page: initial?.include_page ?? true,
  });
  const [voices, setVoices] = useState([
    { id: "af_heart", label: "Heart (female, US)" },
  ]);
  useEffect(() => {
    let active = true;
    void request<{ voices: typeof voices }>("/v1/ai-voices")
      .then((value) => {
        if (active) setVoices(value.voices);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  const preferences: Preferences = {
    ...(productionStyle === "detailed"
      ? { production_style: productionStyle }
      : {}),
    audience:
      choices.audience === "researchers" || choices.audience === "industry"
        ? "specialist"
        : "general",
    duration_seconds: duration,
    include_lab: outputs.lab,
    include_video: outputs.video,
    include_page: outputs.page,
    awaiting_video_preferences: false,
    research_video: choices,
  };
  const anyOutput = outputs.video || outputs.lab || outputs.page;
  const complete = choices.sections.length > 0 && anyOutput;
  const disabled = busy;
  return (
    <form
      className="research-preferences preferences-grid"
      onSubmit={(event) => {
        event.preventDefault();
        if (busy || !complete || !ready) return;
        onContinue(preferences);
      }}
    >
      <section className="pref-card" aria-labelledby="pref-outputs">
        <h2 id="pref-outputs">Outputs</h2>
        <div className="segmented multi" role="group" aria-label="Outputs">
          {(
            [
              ["video", "Video"],
              ["lab", "Interactive lab"],
              ["page", "Research page"],
            ] as const
          ).map(([key, text]) => (
            <button
              type="button"
              key={key}
              aria-pressed={outputs[key]}
              className={`segment${outputs[key] ? " active" : ""}`}
              disabled={disabled}
              onClick={() => setOutputs({ ...outputs, [key]: !outputs[key] })}
            >
              {outputs[key] ? "✓ " : ""}
              {text}
            </button>
          ))}
        </div>
        {!anyOutput && <p role="alert">Choose at least one output.</p>}
      </section>

      <section className="pref-card" aria-labelledby="pref-video">
        <h2 id="pref-video">Video</h2>
        <Segmented
          label="Production style"
          name="pref-style"
          value={productionStyle}
          options={
            [
              ["basic", "Basic"],
              ["detailed", "Detailed"],
            ] as const
          }
          disabled={disabled}
          onChange={setProductionStyle}
        />
        <p className="pref-hint">
          {productionStyle === "detailed"
            ? "Custom animation code for every scene; the AI picks Manim or Blender per scene."
            : "Faster template animations."}
        </p>
        <label className="pref-field">
          <span className="pref-label">Length</span>
          <select
            value={duration}
            disabled={disabled}
            onChange={(event) => setDuration(Number(event.target.value))}
          >
            {lengths.map((seconds) => (
              <option key={seconds} value={seconds}>
                {seconds / 60} {seconds === 60 ? "minute" : "minutes"}
              </option>
            ))}
          </select>
        </label>
        <label className="pref-field">
          <span className="pref-label">Audience</span>
          <select
            value={choices.audience}
            disabled={disabled}
            onChange={(event) =>
              setChoices({
                ...choices,
                audience: event.target
                  .value as ResearchVideoPreferences["audience"],
              })
            }
          >
            {audiences.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <Segmented
          label="Technical detail"
          name="pref-detail"
          value={choices.technical_detail}
          options={
            [
              ["accessible", "Accessible"],
              ["balanced", "Balanced"],
              ["technical", "Technical"],
            ] as const
          }
          disabled={disabled}
          onChange={(technical_detail) =>
            setChoices({ ...choices, technical_detail })
          }
        />
      </section>

      <section className="pref-card" aria-labelledby="pref-look">
        <h2 id="pref-look">Look</h2>
        <Segmented
          label="Style"
          name="pref-look-style"
          value={choices.look ?? "surprise"}
          options={looks}
          disabled={disabled}
          onChange={(look) => setChoices({ ...choices, look })}
        />
        <label className="pref-field">
          <span className="pref-label">Colour mood</span>
          <select
            value={choices.colour_mood ?? "any"}
            disabled={disabled}
            onChange={(event) =>
              setChoices({
                ...choices,
                colour_mood: event.target.value as NonNullable<
                  ResearchVideoPreferences["colour_mood"]
                >,
              })
            }
          >
            {moods.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <p className="pref-hint">
          Each video gets a new colour-blind-safe palette that differs from your
          recent projects.
        </p>
      </section>

      <section className="pref-card" aria-labelledby="pref-narration">
        <h2 id="pref-narration">Narration</h2>
        <Segmented
          label="Voiceover"
          name="pref-narration-mode"
          value={choices.narration}
          options={narrationOptions}
          disabled={disabled}
          onChange={(narration) => setChoices({ ...choices, narration })}
        />
        {choices.narration === "ai" && (
          <label className="pref-field">
            <span className="pref-label">AI voice</span>
            <select
              value={choices.voice ?? "af_heart"}
              disabled={disabled}
              onChange={(event) =>
                setChoices({ ...choices, voice: event.target.value })
              }
            >
              {voices.map((voice) => (
                <option key={voice.id} value={voice.id}>
                  {voice.label}
                </option>
              ))}
            </select>
          </label>
        )}
        <p className="pref-hint">
          {choices.narration === "ai"
            ? "The voice is made automatically once the storyboard is ready, and again after narration edits."
            : choices.narration === "uploaded"
              ? "Upload your recording once the storyboard narration exists."
              : "The video uses on-screen text and captions, without a voice."}
        </p>
      </section>

      <section className="pref-card wide" aria-labelledby="pref-sections">
        <h2 id="pref-sections">Content</h2>
        <p className="pref-hint">
          Sections to include. An unticked section is left out of the video
          entirely.
        </p>
        <div className="pref-checks">
          {sections.map((section) => (
            <label className="check" key={section}>
              <input
                type="checkbox"
                disabled={disabled}
                checked={choices.sections.includes(section)}
                onChange={(event) =>
                  setChoices({
                    ...choices,
                    sections: event.target.checked
                      ? [...choices.sections, section]
                      : choices.sections.filter((value) => value !== section),
                  })
                }
              />
              {section}
            </label>
          ))}
        </div>
        {!choices.sections.length && (
          <p role="alert">Select at least one section.</p>
        )}
      </section>

      {figures ? (
        <section className="pref-card wide" aria-labelledby="pref-figures">
          <h2 id="pref-figures">Figures</h2>
          {figures}
        </section>
      ) : null}

      <div className="pref-actions wide">
        <button
          type="submit"
          className="primary-cta"
          disabled={busy || !complete || !ready}
        >
          {busy
            ? "Saving…"
            : ready
              ? "Continue: AI reads the paper and drafts the prompts →"
              : "Waiting for the file checks…"}
        </button>
      </div>
    </form>
  );
}
