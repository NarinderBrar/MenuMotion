import type {
  FigureProposal,
  SceneSpec,
} from "../../../packages/spec-types/src/generated.ts";

export type FigureTone = "neutral" | "good" | "warn";

export interface SceneFigure {
  figureId: string;
  page: number;
  /** Short treatment badge, e.g. "Recreated". */
  badge: string;
  tone: FigureTone;
  /** What still blocks the chosen treatment, when anything does. */
  missing: string[];
  imageUrl: string | null;
}

/**
 * Figures a scene shows or cites, with the author's Check Inputs treatment and whether
 * the scene honours it. Matches the API's figure workflow: a figure is related when the
 * scene is one of its production bindings, cites it, or shows it as an image.
 */
export function sceneFigures(
  scene: SceneSpec,
  proposals: readonly FigureProposal[],
  images: Record<string, string> = {},
): SceneFigure[] {
  const cited = new Set((scene.sources ?? []).map((s) => s.evidence_id));
  const params = (scene.visual?.params ?? {}) as Record<string, unknown>;
  return proposals
    .filter(
      (p) =>
        p.production.some((b) => b.scene_id === scene.id) ||
        cited.has(p.figure_id) ||
        params.figure_id === p.figure_id ||
        params.comparison_id === p.figure_id,
    )
    .map((p) => {
      const ready = p.readiness === "ready_for_review";
      const [badge, tone] = treatmentBadge(p.requested_treatment, ready);
      const fellBack =
        p.requested_treatment === "animate" &&
        (p.proposed_treatment === "animate_original" ||
          ((scene.generation?.route === "fallback" ||
            scene.generation?.route === "template") &&
            ((scene.visual?.template === "figure_callout@1" &&
              params.figure_id === p.figure_id &&
              params.motion === "guided") ||
              (scene.visual?.template === "image_compare@1" &&
                (params.figure_id === p.figure_id ||
                  params.comparison_id === p.figure_id) &&
                Boolean(params.focus || params.registration)))));
      return {
        figureId: p.figure_id,
        page: p.source.page,
        badge:
          scene.presentation === "text"
            ? "Textual presentation"
            : fellBack
              ? "Recreation fell back to original"
              : badge,
        tone:
          scene.presentation === "text" ? "neutral" : fellBack ? "warn" : tone,
        missing: ready ? [] : p.missing_inputs,
        imageUrl: images[p.figure_id] ?? null,
      };
    });
}

function treatmentBadge(
  treatment: FigureProposal["requested_treatment"],
  ready: boolean,
): [string, FigureTone] {
  if (treatment === "exclude") return ["Excluded figure", "warn"];
  if (treatment === "animate")
    return ready ? ["Recreated", "good"] : ["Recreation needs input", "warn"];
  const label =
    treatment === "animate_original"
      ? "Original + guided motion"
      : "Original figure";
  return ready ? [label, "neutral"] : [`${label}: needs changes`, "warn"];
}
