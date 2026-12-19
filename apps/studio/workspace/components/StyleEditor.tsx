import { useEffect, useState } from "react";
import type { StyleGuide } from "../../../../packages/spec-types/src/generated.ts";
import type { DraftEditor } from "../logic.ts";
import { useChangeBatches } from "../ChangeBatchesContext.tsx";

const FONTS = ["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"] as const;

/**
 * The storyboard's visual style (owner, 2026-11-20, token plan 3.4): the palette picked
 * for this project plus the AI's direction. Saving edits the draft; "Regenerate scenes
 * with this style" stages a regeneration of every generated scene.
 */
export function StyleEditor({
  editor,
  locked,
}: {
  editor: DraftEditor;
  locked: boolean;
}) {
  const document = editor.state.document;
  const saved = document.storyboard.style_guide ?? null;
  const [style, setStyle] = useState<StyleGuide | null>(saved);
  const { stageRegenerate } = useChangeBatches();
  useEffect(() => setStyle(saved), [JSON.stringify(saved)]);
  if (!style) {
    return (
      <p className="muted">
        The style is chosen when the custom animations are generated.
      </p>
    );
  }
  const changed = JSON.stringify(style) !== JSON.stringify(saved);
  const generated = document.storyboard.scenes.filter(
    (scene) =>
      scene.visual?.adapter === "manim_code" ||
      scene.visual?.adapter === "blender_code" ||
      scene.generation?.adapter,
  );
  const colour = (label: string, value: string, set: (v: string) => void) => (
    <label className="style-colour" key={label}>
      <input
        type="color"
        value={value}
        disabled={locked}
        aria-label={label}
        onChange={(event) => set(event.target.value)}
      />
      <span>{label}</span>
    </label>
  );
  return (
    <div className="style-editor">
      <div className="style-colours">
        {colour("Background", style.background, (background) =>
          setStyle({ ...style, background }),
        )}
        {colour("Text", style.foreground, (foreground) =>
          setStyle({ ...style, foreground }),
        )}
        {style.palette.map((value, index) =>
          colour(`Accent ${index + 1}`, value, (next) =>
            setStyle({
              ...style,
              palette: style.palette.map((item, i) =>
                i === index ? next : item,
              ) as StyleGuide["palette"],
            }),
          ),
        )}
      </div>
      <label className="style-field">
        Font
        <select
          value={style.font}
          disabled={locked}
          onChange={(event) =>
            setStyle({
              ...style,
              font: event.target.value as StyleGuide["font"],
            })
          }
        >
          {FONTS.map((font) => (
            <option key={font} value={font}>
              {font}
            </option>
          ))}
        </select>
      </label>
      <label className="style-field">
        Direction
        <textarea
          rows={4}
          maxLength={1600}
          disabled={locked}
          value={style.direction}
          onChange={(event) =>
            setStyle({ ...style, direction: event.target.value })
          }
        />
      </label>
      <div className="style-actions">
        <button
          type="button"
          disabled={locked || !changed || !style.direction.trim()}
          onClick={() =>
            editor.edit({
              ...document,
              storyboard: { ...document.storyboard, style_guide: style },
            })
          }
        >
          Save style
        </button>
        <button
          type="button"
          className="secondary"
          disabled={locked || changed || generated.length === 0}
          title={
            changed ? "Save the style first" : "Stage every generated scene"
          }
          onClick={() => {
            for (const scene of generated)
              stageRegenerate(
                { surface: "video", item: scene.id },
                undefined,
                "Regenerate this scene's custom animation with the storyboard's current style. Keep narration, timing and evidence unchanged.",
              );
          }}
        >
          Regenerate scenes with this style
        </button>
      </div>
      <p className="muted">
        Regeneration is staged for {generated.length} scene
        {generated.length === 1 ? "" : "s"}; click Submit changes to start it.
      </p>
    </div>
  );
}
