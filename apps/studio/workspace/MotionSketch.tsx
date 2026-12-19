import { useId } from "react";
import type { MotionSketch as Sketch, SketchState } from "./motion-sketch.ts";
import { sketchObjects, sketchTime } from "./motion-sketch.ts";

function labelLines(label: string): string[] {
  const lines: string[] = [];
  let line = "";
  for (const word of label.split(/\s+/)) {
    if (line && `${line} ${word}`.length > 22) {
      lines.push(line);
      line = word;
    } else line = line ? `${line} ${word}` : word;
  }
  if (line) lines.push(line);
  return lines;
}

function Shape({
  item,
  marker,
  figures,
}: {
  item: SketchState;
  marker: string;
  figures: Record<string, string>;
}) {
  const w = item.width * 9.6;
  const h = item.height * 4.8;
  if (item.shape === "figure")
    return item.figure_id && figures[item.figure_id] ? (
      <image
        href={figures[item.figure_id]}
        x={-w / 2}
        y={-h / 2}
        width={w}
        height={h}
        preserveAspectRatio="xMidYMid meet"
        style={{ filter: "grayscale(0.85)" }}
      />
    ) : (
      <rect x={-w / 2} y={-h / 2} width={w} height={h} strokeDasharray="5 4" />
    );
  if (item.shape === "circle") return <circle r={Math.min(w, h) / 2} />;
  if (item.shape === "line" || item.shape === "arrow")
    return (
      <line
        x1={-w / 2}
        y1={-h / 2}
        x2={w / 2}
        y2={h / 2}
        markerEnd={item.shape === "arrow" ? `url(#${marker})` : undefined}
      />
    );
  return (
    <rect
      x={-w / 2}
      y={-h / 2}
      width={w}
      height={h}
      rx={item.shape === "capsule" ? Math.min(w, h) / 2 : 6}
    />
  );
}

/** Render only reviewed primitives and numeric keyframes; no generated markup or code. */
export function MotionSketch({
  sketch,
  seconds,
  duration,
  compact = false,
  figures = {},
  theme = "dark",
}: {
  sketch: Sketch;
  seconds: number;
  duration: number;
  compact?: boolean;
  figures?: Record<string, string> | undefined;
  theme?: "dark" | "light";
}) {
  const id = useId().replaceAll(":", "");
  const at = sketchTime(seconds, duration);
  const objects = sketchObjects(sketch, at);
  const Frame = compact ? "span" : "figure";
  const isDark = theme === "dark";

  return (
    <Frame
      className={`motion-sketch ${compact ? "compact" : ""} ${isDark ? "theme-dark" : "theme-light"}`}
      aria-label={
        compact ? "Sketch storyboard thumbnail" : "Animated sketch storyboard"
      }
    >
      <svg
        viewBox="0 0 960 540"
        role="img"
        fontFamily="system-ui, -apple-system, sans-serif"
        aria-label={sketch.description}
        data-sketch-frame={Math.floor(seconds * 5)}
      >
        <defs>
          <pattern
            id={`${id}-paper`}
            width="24"
            height="24"
            patternUnits="userSpaceOnUse"
          >
            <path
              d="M24 0H0V24"
              fill="none"
              stroke={isDark ? "rgba(56, 189, 248, 0.08)" : "#d9d0bf"}
              strokeWidth="0.6"
            />
          </pattern>
          <marker
            id={`${id}-arrow`}
            markerWidth="8"
            markerHeight="8"
            refX="6"
            refY="3"
            orient="auto"
          >
            <path
              d="M0 0L6 3L0 6"
              fill="none"
              stroke="context-stroke"
              strokeWidth="1.5"
            />
          </marker>
          {isDark && (
            <radialGradient id={`${id}-bg-glow`} cx="50%" cy="50%" r="65%">
              <stop offset="0%" stopColor="#0e1f38" stopOpacity="0.8" />
              <stop offset="100%" stopColor="#060b14" stopOpacity="1" />
            </radialGradient>
          )}
        </defs>

        {/* Canvas Background */}
        <rect
          width="960"
          height="540"
          fill={isDark ? `url(#${id}-bg-glow)` : "#f6f1e6"}
        />
        <rect width="960" height="540" fill={`url(#${id}-paper)`} />

        {/* Dynamic Animated Primitives */}
        {objects.map((item) => (
          <g
            key={item.id}
            data-sketch-object={item.id}
            opacity={item.opacity}
            transform={`translate(${item.x * 9.6} ${item.y * 4.8})`}
          >
            <g
              transform={`rotate(${item.rotation}) scale(${item.scale})`}
              stroke={
                isDark
                  ? item.accent
                    ? "#38bdf8"
                    : "#f1f5f9"
                  : item.accent
                    ? "#285f79"
                    : "#37382e"
              }
              strokeWidth={isDark ? "2.6" : "2.5"}
              strokeLinecap="round"
              strokeLinejoin="round"
              fill="none"
            >
              <Shape item={item} marker={`${id}-arrow`} figures={figures} />
            </g>
            <text
              y={item.height * 2.4 * item.scale + 27}
              textAnchor={
                item.x < 15 ? "start" : item.x > 85 ? "end" : "middle"
              }
              fill={isDark ? "#f8fafc" : "#37382e"}
              fontSize="19"
              fontWeight="500"
              style={{
                textShadow: isDark ? "0 2px 4px rgba(0,0,0,0.8)" : "none",
              }}
            >
              {labelLines(item.label).map((line, index) => (
                <tspan key={index} x="0" dy={index ? 21 : 0}>
                  {line}
                </tspan>
              ))}
            </text>
          </g>
        ))}
      </svg>
    </Frame>
  );
}
