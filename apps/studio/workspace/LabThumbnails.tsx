import { useEffect, useRef, useState } from "react";
import { request } from "./logic.ts";
import type { ProjectEvent } from "./project-events.ts";
import { subscribeProjectEvents } from "./project-events.ts";
import type { ChapterThumbnail } from "./lab-thumbnails.ts";
import {
  LAB_PREVIEW_EVENT,
  LABEL_TEXT,
  alternativeChapter,
  applyPreviewEvent,
  projectIdFromUrl,
  statusText,
  thumbnailUrl,
} from "./lab-thumbnails.ts";

/** Labelled per-chapter thumbnails (4.7.8) and unsupported placeholders (4.7.9).
 * `savedVersion` is the autosaved draft version: the server renders the saved draft,
 * and only chapters whose content hash changed get a new job. */
export function LabThumbnails({
  projectUrl,
  savedVersion,
  onOpen,
}: {
  projectUrl: string;
  savedVersion: number;
  onOpen: (chapterId: string) => void;
}) {
  const [states, setStates] = useState<ChapterThumbnail[]>([]);
  const [problem, setProblem] = useState("");
  // Events can arrive before the POST response; keep them to fold in afterwards.
  const seen = useRef<ProjectEvent[]>([]);
  useEffect(() => {
    const projectId = projectIdFromUrl(projectUrl);
    if (!projectId) return;
    seen.current = [];
    return subscribeProjectEvents(projectId, [LAB_PREVIEW_EVENT], (event) => {
      seen.current = [...seen.current.slice(-499), event];
      setStates((current) => applyPreviewEvent(current, event));
    });
  }, [projectUrl]);
  useEffect(() => {
    let cancelled = false;
    // Debounce bursts of autosaves into one request.
    const timer = window.setTimeout(() => {
      request<{ chapters: ChapterThumbnail[] }>(
        `${projectUrl}/lab-previews`,
        "POST",
        {},
      )
        .then((result) => {
          if (!cancelled) {
            setStates(seen.current.reduce(applyPreviewEvent, result.chapters));
            setProblem("");
          }
        })
        .catch((error: unknown) => {
          if (!cancelled)
            setProblem(
              error instanceof Error
                ? `Thumbnails unavailable: ${error.message}`
                : "Thumbnails unavailable.",
            );
        });
    }, 800);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [projectUrl, savedVersion]);
  if (!states.length && !problem) return null;
  return (
    <section aria-label="Lab chapter thumbnails" className="lab-thumbnails">
      <h3>Chapter thumbnails</h3>
      {problem && <p role="status">{problem}</p>}
      <ul>
        {states.map((state) => {
          const target =
            state.status === "unsupported"
              ? alternativeChapter(states, state.chapter_id)
              : null;
          return (
            <li
              key={state.chapter_id}
              className={`thumbnail thumbnail-${state.status}`}
              data-testid="lab-thumbnail"
              data-status={state.status}
            >
              {state.status === "rendered" && state.artifact_id ? (
                <button
                  className="thumbnail-image"
                  aria-label={`Preview ${state.title}`}
                  onClick={() => onOpen(state.chapter_id)}
                >
                  <img
                    src={thumbnailUrl(projectUrl, state.artifact_id)}
                    alt={`${state.title}: chart from the lab, ${LABEL_TEXT[state.evidence_label] ?? "unlabelled"}`}
                    width={320}
                    height={200}
                  />
                </button>
              ) : (
                <div className="thumbnail-placeholder" aria-hidden="true">
                  {state.status === "unsupported" ? "Unsupported" : "…"}
                </div>
              )}
              <p className="thumbnail-title">
                {state.title}{" "}
                <span className="badge">
                  {LABEL_TEXT[state.evidence_label] ?? state.evidence_label}
                </span>
              </p>
              <p className="muted" role="status">
                {statusText(state)}
              </p>
              {state.status === "unsupported" && (
                <p>
                  Suggested alternative:{" "}
                  {state.alternative || "a data explorer chart"}.{" "}
                  {target ? (
                    <button
                      className="secondary"
                      onClick={() => onOpen(target)}
                    >
                      Open {states.find((s) => s.chapter_id === target)?.title}
                    </button>
                  ) : (
                    "Add a chapter with a lab chart to use it."
                  )}
                </p>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
