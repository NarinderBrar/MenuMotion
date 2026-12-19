/** Deterministic, data-only sampling for a 5 FPS sketch storyboard. */
export const SKETCH_FPS = 5;
export type SketchObject = {
  id: string;
  shape: "circle" | "box" | "capsule" | "line" | "arrow" | "figure";
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  rotation?: number;
  accent?: boolean;
  detail?: "plain" | "metal" | "glass" | "particle" | "fluid" | "field";
  figure_id?: string | null;
};
export type SketchTrack = {
  target: string;
  property: "x" | "y" | "rotation" | "scale" | "opacity";
  keys: { at: number; value: number }[];
};
export type MotionSketch = {
  description: string;
  objects: SketchObject[];
  tracks: SketchTrack[];
  beats: { at: number; text: string }[];
};
export type BoundSketch = {
  scene_id: string;
  scene_hash: string;
  sketch: MotionSketch;
  figures?: Record<string, string>;
};
export type SketchState = SketchObject & { scale: number; opacity: number };

export function findSketch(
  sketches: BoundSketch[],
  sceneId?: string,
  sceneHash?: string | null,
): MotionSketch | undefined {
  if (!sceneHash) return undefined;
  return sketches.find(
    (item) => item.scene_id === sceneId && item.scene_hash === sceneHash,
  )?.sketch;
}

export function sketchTime(seconds: number, duration: number): number {
  return Math.min(
    1,
    Math.max(
      0,
      Math.floor(seconds * SKETCH_FPS) / SKETCH_FPS / Math.max(duration, 0.001),
    ),
  );
}
export function interpolate(keys: SketchTrack["keys"], at: number): number {
  const first = keys[0];
  if (!first) return 0;
  if (at <= first.at) return first.value;
  let left = first;
  for (const right of keys.slice(1)) {
    if (at <= right.at) {
      const fraction = (at - left.at) / (right.at - left.at);
      return left.value + (right.value - left.value) * fraction;
    }
    left = right;
  }
  return left.value;
}
export function sketchObjects(sketch: MotionSketch, at: number): SketchState[] {
  return sketch.objects.map((object) => {
    const state: SketchState = {
      ...object,
      rotation: object.rotation ?? 0,
      scale: 1,
      opacity: 1,
    };
    for (const track of sketch.tracks) {
      if (track.target === object.id)
        state[track.property] = interpolate(track.keys, at);
    }
    return state;
  });
}
export function sketchBeat(sketch: MotionSketch, at: number): string {
  return (
    sketch.beats.filter((beat) => beat.at <= at).at(-1)?.text ??
    sketch.description
  );
}
