// Plain-language visual style of a scene (plan 3.12.6) and the request that changes it.
import type { StoryboardSpec } from "../../../packages/spec-types/src/generated.ts";

export function isDetailedStoryboard(board: StoryboardSpec): boolean {
  if (board.production_style) return board.production_style === "detailed";
  return (
    board.scenes.some((scene) => Boolean(scene.direction)) ||
    Boolean(
      board.style_guide &&
        board.scenes.length &&
        board.scenes.every((scene) => scene.generation),
    )
  );
}

export type StyleId =
  | "chart"
  | "stages"
  | "diagram"
  | "3d"
  | "title"
  | "sketch";

export const STYLE_LABELS: Record<StyleId, string> = {
  chart: "Chart of your data",
  stages: "Step-by-step diagram",
  diagram: "2D diagram",
  "3d": "3D animation with Blender",
  title: "Title card",
  sketch: "Storyboard sketch",
};

export function styleOf(template: string | null | undefined): StyleId | null {
  const name = (template ?? "").split("@")[0] ?? "";
  if (name === "line_reveal" || name === "scatter_fit") return "chart";
  if (["stage_sequence", "mechanism_sequence"].includes(name)) return "stages";
  if (name === "title_card") return "title";
  if (name === "concept_sketch") return "sketch";
  if (["hero_object_closeup", "lab_replay"].includes(name)) return "3d";
  if (
    [
      "flow_chain",
      "figure_callout",
      "equation_build",
      "equation_explain",
      "pipeline_trace",
      "network_graph",
    ].includes(name)
  )
    return "diagram";
  return null;
}

/** The written change request a style switch adds; Submit changes applies it. */
export function styleRequest(style: StyleId): string {
  return (
    `Change this scene's visual style to: ${STYLE_LABELS[style].toLowerCase()}. ` +
    "Keep its narration, timing and evidence."
  );
}
