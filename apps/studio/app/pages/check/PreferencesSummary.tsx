import { Link } from "react-router";
import { paths } from "../../routes.ts";
import type { Preferences } from "../upload-logic.ts";

const NARRATION: Record<string, string> = {
  ai: "AI voice",
  uploaded: "My own voice",
  silent: "Captions only",
};
const LOOK: Record<string, string> = {
  surprise: "Surprise me",
  light: "Light",
  dark: "Dark",
  paper: "Match the paper",
};

/** Read-only view of the saved Preferences step (Preferences and Prompt pages). */
export function PreferencesSummary({
  preferences,
  project,
  editable,
  voiceLabel,
  durationSeconds,
}: {
  preferences: Preferences | undefined;
  project: string | null;
  /** Show the "Edit preferences" link (before the storyboard exists). */
  editable: boolean;
  voiceLabel?: string;
  durationSeconds?: number | undefined;
}) {
  if (!preferences?.research_video) return null;
  const video = preferences.research_video;
  const duration = durationSeconds ?? preferences.duration_seconds;
  const outputs = [
    preferences.include_video !== false && "Video",
    preferences.include_lab && "Interactive lab",
    preferences.include_page !== false && "Research page",
  ].filter(Boolean);
  const rows: [string, string][] = [
    ["Outputs", outputs.join(", ") || "None"],
    [
      "Style",
      preferences.production_style === "detailed" ? "Detailed" : "Basic",
    ],
    [
      "Length",
      `${duration} seconds${durationSeconds !== undefined ? " (resolved)" : ""}`,
    ],
    ["Audience", video.audience],
    ["Detail", video.technical_detail],
    [
      "Narration",
      video.narration === "ai"
        ? `AI voice · ${voiceLabel ?? video.voice ?? "af_heart"}`
        : (NARRATION[video.narration] ?? video.narration),
    ],
    [
      "Look",
      `${LOOK[video.look ?? "surprise"]}${video.colour_mood && video.colour_mood !== "any" ? ` · ${video.colour_mood}` : ""}`,
    ],
    ["Sections", video.sections.join(", ")],
  ];
  return (
    <section className="compact-card preferences-summary">
      <h2>Preferences</h2>
      <dl>
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {editable && project ? (
        <Link className="secondary-link" to={paths.preferences(project)}>
          Edit preferences
        </Link>
      ) : null}
    </section>
  );
}
