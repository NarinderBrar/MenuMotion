import type { ProjectSpec } from "../../../packages/spec-types/src/generated.ts";

/** Chart scenes that name a dataset but have no canonical result bound (Task 4.5). */
export function unboundChartScenes(document: ProjectSpec): string[] {
  return document.storyboard.scenes
    .filter((scene) => {
      const visual = scene.visual;
      return (
        visual?.adapter === "matplotlib" &&
        typeof visual.params?.dataset_id === "string" &&
        !visual.results_ref
      );
    })
    .map((scene) => scene.id);
}
