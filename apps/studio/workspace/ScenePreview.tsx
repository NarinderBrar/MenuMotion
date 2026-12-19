import { useEffect, useRef, useState } from "react";
import type { Preview, Previews } from "./scene-previews.ts";
import { clipAt, sketchPlaceholder } from "./scene-previews.ts";
import { useNarration } from "./NarrationContext.tsx";
import { MotionSketch } from "./MotionSketch.tsx";
import type { BoundSketch } from "./motion-sketch.ts";
import { findSketch } from "./motion-sketch.ts";
import { STYLE_LABELS, styleOf } from "./scene-style.ts";

export function ScenePreview({
  preview,
  compact = false,
}: {
  preview?: Preview | undefined;
  compact?: boolean;
}) {
  return (
    <figure
      className={`scene-preview ${compact ? "compact" : ""}`}
      data-preview-scene={preview?.scene_id}
    >
      {preview?.artifact_url && !preview.outcome?.render_blocked ? (
        <img
          src={preview.artifact_url}
          alt={`Scene still: ${preview.evidence_label.replaceAll("_", " ")}`}
        />
      ) : (
        <p role="status">{plainPreviewStatus(preview)}</p>
      )}
      {!compact && (
        <figcaption>
          {preview?.reason ?? plainPreviewStatus(preview)}
        </figcaption>
      )}
    </figure>
  );
}

export function AnimaticPlayer({
  data,
  error,
  activeSceneId,
  onSceneChange,
  seekSelection = 0,
  sketches = [],
  activeScene,
  scenes = [],
}: {
  data: Previews | null;
  error: string;
  /** Selected scene; playback can also update this as it advances. */
  activeSceneId?: string;
  /** Called while playing as the animatic moves into another scene. */
  onSceneChange?: (sceneId: string) => void;
  /** Changes only for an explicit thumbnail selection, including the current scene. */
  seekSelection?: number;
  sketches?: BoundSketch[];
  activeScene?: {
    id: string;
    title: string;
    narration: { text: string; start: number; end: number };
    visual?: { template?: string } | null;
    evidence_label?: string;
    presentation?: string | null;
  };
  scenes?: Array<{
    id: string;
    title: string;
    narration: { text: string; start: number; end: number };
  }>;
}) {
  const [seconds, setSeconds] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [muted, setMuted] = useState(false);

  const narration = useNarration();
  const audioRef = useRef<HTMLAudioElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const playerContainerRef = useRef<HTMLDivElement>(null);
  const [audioError, setAudioError] = useState("");
  // Bumped on a jump, so a playing animatic restarts its clock from the new spot.
  const [anchor, setAnchor] = useState(0);
  // The scene the animatic itself last selected while playing.
  const reported = useRef<string | undefined>(undefined);
  const handledSelection = useRef(0);
  const pendingSelection = seekSelection !== handledSelection.current;
  const duration = data?.timeline.duration_s ?? 0;

  useEffect(() => {
    setPlaying(false);
    setSeconds(0);
  }, [data?.timeline.clips.map((clip) => clip.content_hash).join(",")]);

  useEffect(() => {
    if (!playing) return;
    const audio =
      narration.ready && narration.audioUrl ? audioRef.current : null;
    setAudioError("");
    if (audio) {
      audio.playbackRate = speed;
      audio.muted = muted;
      audio.currentTime = seconds;
      void audio.play().catch(() => {
        setAudioError(
          "Audio could not start. Press Play again after it loads.",
        );
        setPlaying(false);
      });
    }
    const origin = performance.now() - (seconds * 1000) / speed;
    const timer = window.setInterval(() => {
      const next = Math.min(
        duration,
        audio
          ? audio.currentTime
          : ((performance.now() - origin) / 1000) * speed,
      );
      setSeconds(next);
      if (next >= duration) setPlaying(false);
    }, 50);
    return () => {
      window.clearInterval(timer);
      audio?.pause();
    };
  }, [
    playing,
    duration,
    anchor,
    narration.audioUrl,
    narration.ready,
    speed,
    muted,
  ]);

  const clip = clipAt(data?.timeline.clips ?? [], seconds);
  const sketch = findSketch(sketches, clip?.scene_id, clip?.content_hash);
  useEffect(() => {
    const video = videoRef.current;
    if (!video || !clip) return;
    const localTime = Math.max(0, seconds - clip.start_s);
    if (Math.abs(video.currentTime - localTime) > 0.25)
      video.currentTime = localTime;
    video.playbackRate = speed;
    if (playing) {
      if (video.paused) void video.play().catch(() => setPlaying(false));
    } else video.pause();
  }, [seconds, playing, speed, clip?.scene_id, clip?.video_url]);
  // One view (owner, 2026-11-20): the detailed animation, falling back to the best
  // preview this scene has when no animation exists yet.
  const blocked = Boolean(clip?.outcome?.render_blocked);
  const view: "animation" | "frame" | "sketch" =
    !blocked && clip?.video_url
      ? "animation"
      : !blocked && clip?.artifact_url
        ? "frame"
        : "sketch";
  const placeholder = blocked
    ? {
        message: clip?.outcome?.message ?? "Requested visual unavailable",
        pending: false,
      }
    : sketchPlaceholder(
        data?.previews.find(
          (item) =>
            item.scene_id === clip?.scene_id &&
            item.content_hash === clip?.content_hash,
        ),
      );

  const clips = data?.timeline.clips ?? [];
  const currentClipIndex = clips.findIndex(
    (candidate) => candidate.scene_id === (clip?.scene_id || activeSceneId),
  );
  const activeIndex =
    currentClipIndex >= 0
      ? currentClipIndex
      : scenes.findIndex((candidate) => candidate.id === activeSceneId);
  const safeIndex = Math.max(0, activeIndex);
  const totalScenesCount = clips.length || scenes.length || 1;

  useEffect(() => {
    // A scene chosen by the author (not by playback) jumps there, playing or not.
    if (
      pendingSelection ||
      !activeSceneId ||
      activeSceneId === reported.current
    )
      return;
    const target = data?.timeline.clips.find(
      (candidate) => candidate.scene_id === activeSceneId,
    );
    if (target && clip?.scene_id !== activeSceneId) {
      setSeconds(target.start_s);
      setAnchor((value) => value + 1);
    }
  }, [activeSceneId, data]);

  useEffect(() => {
    if (!pendingSelection) return;
    const target = data?.timeline.clips.find(
      (candidate) => candidate.scene_id === activeSceneId,
    );
    if (!target) return;
    handledSelection.current = seekSelection;
    reported.current = target.scene_id;
    setSeconds(target.start_s);
    setAnchor((value) => value + 1);
  }, [seekSelection, activeSceneId, data]);

  useEffect(() => {
    if (
      !pendingSelection &&
      playing &&
      clip &&
      clip.scene_id !== activeSceneId
    ) {
      reported.current = clip.scene_id;
      onSceneChange?.(clip.scene_id);
    }
  }, [playing, clip?.scene_id, pendingSelection]);

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      void playerContainerRef.current?.requestFullscreen();
    } else {
      void document.exitFullscreen();
    }
  };

  return (
    <section
      className="animatic modern-video-player"
      aria-label="Scene animatic"
    >
      {error && (
        <p role="alert" className="player-alert-banner">
          {error}
        </p>
      )}
      {audioError && (
        <p role="alert" className="player-alert-banner">
          {audioError}
        </p>
      )}
      {!narration.ready && (
        <p role="status">
          Animation previews can play silently while narration prepares.
        </p>
      )}

      {/* Top Bar: Mode Switcher & Scene Pagination */}
      <div className="player-top-header">
        <div className="scene-nav-stepper">
          <button
            type="button"
            className="stepper-nav-arrow"
            disabled={safeIndex <= 0}
            onClick={() => {
              if (safeIndex > 0) {
                const prevId =
                  clips[safeIndex - 1]?.scene_id || scenes[safeIndex - 1]?.id;
                if (prevId) onSceneChange?.(prevId);
              }
            }}
            aria-label="Previous scene"
          >
            ‹
          </button>
          <span className="stepper-count-pill">
            Scene {String(safeIndex + 1).padStart(2, "0")} of{" "}
            {String(totalScenesCount).padStart(2, "0")}
          </span>
          <button
            type="button"
            className="stepper-nav-arrow"
            disabled={safeIndex >= totalScenesCount - 1}
            onClick={() => {
              if (safeIndex < totalScenesCount - 1) {
                const nextId =
                  clips[safeIndex + 1]?.scene_id || scenes[safeIndex + 1]?.id;
                if (nextId) onSceneChange?.(nextId);
              }
            }}
            aria-label="Next scene"
          >
            ›
          </button>
        </div>
      </div>

      {/* 16:9 Screen Theater */}
      <div
        className={`sketch-frame modern-theater ${playing ? "playing" : ""}`}
        ref={playerContainerRef}
      >
        {view === "animation" && clip?.video_url ? (
          <video
            key={clip.video_url}
            ref={videoRef}
            className="sketch-shot render-output-view"
            src={clip.video_url}
            muted
            playsInline
            preload="auto"
            aria-label={`Detailed animation for ${clip.scene_id}`}
            onLoadedMetadata={() => {
              if (videoRef.current)
                videoRef.current.currentTime = Math.max(
                  0,
                  seconds - clip.start_s,
                );
            }}
            onError={() =>
              setAudioError(
                "The scene animation could not be loaded. Reload to retry.",
              )
            }
          />
        ) : view === "frame" && clip?.artifact_url ? (
          <img
            key={clip.scene_id}
            className="sketch-shot render-output-view"
            src={clip.artifact_url}
            alt={
              clip.outcome?.selected_adapter === "blender_code"
                ? "Blender rendered preview frame"
                : `Rendered preview for shot ${clip.scene_id}`
            }
          />
        ) : !blocked && sketch && clip ? (
          <MotionSketch
            sketch={sketch}
            seconds={seconds - clip.start_s}
            duration={clip.duration_s}
            figures={
              sketches.find(
                (item) =>
                  item.scene_id === clip.scene_id &&
                  item.scene_hash === clip.content_hash,
              )?.figures
            }
          />
        ) : !blocked && clip?.artifact_url ? (
          <img
            key={clip.scene_id}
            className="sketch-shot"
            src={clip.artifact_url}
            alt={`Storyboard sketch for shot ${clip.scene_id}`}
          />
        ) : (
          <div className="sketch-loading-state">
            {placeholder.pending && <span className="spinner-icon"></span>}
            <p role="status">{placeholder.message}</p>
          </div>
        )}
      </div>

      {clip?.outcome && (
        <p role="status">
          {clip.outcome.label}. {clip.outcome.message}
        </p>
      )}
      {narration.audioUrl && (
        <audio
          ref={audioRef}
          src={narration.audioUrl}
          preload="auto"
          onEnded={() => setPlaying(false)}
          onError={() => {
            setPlaying(false);
            setAudioError("Narration audio could not be loaded.");
          }}
        />
      )}

      {/* Modern Player Controls Bar */}
      <div className="modern-player-controls-bar">
        {/* Play/Pause Button */}
        <button
          type="button"
          className="ctrl-action-btn play-pause-btn"
          disabled={!duration}
          onClick={() => {
            if (seconds >= duration) setSeconds(0);
            setPlaying(!playing);
          }}
          aria-label={playing ? "Pause storyboard" : "Play storyboard"}
        >
          {playing ? (
            <svg viewBox="0 0 24 24" fill="currentColor" width="16" height="16">
              <rect x="6" y="4" width="4" height="16" rx="1" />
              <rect x="14" y="4" width="4" height="16" rx="1" />
            </svg>
          ) : (
            <svg viewBox="0 0 24 24" fill="currentColor" width="16" height="16">
              <polygon points="5 3 19 12 5 21 5 3" />
            </svg>
          )}
        </button>

        {/* Rewind 10s */}
        <button
          type="button"
          className="ctrl-action-btn skip-btn"
          disabled={!duration}
          onClick={() => {
            setSeconds((prev) => Math.max(0, prev - 10));
            setAnchor((v) => v + 1);
          }}
          title="Rewind 10 seconds"
          aria-label="Rewind 10 seconds"
        >
          <span className="skip-glyph">⟲</span>
          <span className="skip-text">10</span>
        </button>

        {/* Fast-Forward 10s */}
        <button
          type="button"
          className="ctrl-action-btn skip-btn"
          disabled={!duration}
          onClick={() => {
            setSeconds((prev) => Math.min(duration, prev + 10));
            setAnchor((v) => v + 1);
          }}
          title="Fast-forward 10 seconds"
          aria-label="Fast-forward 10 seconds"
        >
          <span className="skip-glyph">⟳</span>
          <span className="skip-text">10</span>
        </button>

        {/* Speed Selector */}
        <div className="ctrl-speed-wrap">
          <select
            className="speed-dropdown"
            value={speed}
            onChange={(e) => {
              const val = Number(e.target.value);
              setSpeed(val);
              if (audioRef.current) audioRef.current.playbackRate = val;
            }}
            aria-label="Playback speed"
          >
            <option value="0.5">0.5x</option>
            <option value="0.75">0.75x</option>
            <option value="1">1.0x</option>
            <option value="1.25">1.25x</option>
            <option value="1.5">1.5x</option>
            <option value="2">2.0x</option>
          </select>
        </div>

        {/* Cyan Scrubber Bar */}
        <div className="ctrl-scrubber-container">
          <label className="visually-hidden" htmlFor="animatic-position-slider">
            Animatic position
          </label>
          <input
            id="animatic-position-slider"
            aria-label="Animatic position"
            type="range"
            className="modern-cyan-scrubber"
            min={0}
            max={duration || 1}
            step={0.05}
            value={seconds}
            style={{
              background: `linear-gradient(to right, #06b6d4 ${(seconds / (duration || 1)) * 100}%, #1e293b ${(seconds / (duration || 1)) * 100}%)`,
            }}
            onChange={(event) => {
              setPlaying(false);
              const val = Number(event.target.value);
              setSeconds(val);
              if (audioRef.current) audioRef.current.currentTime = val;
            }}
          />
        </div>

        {/* Time Display */}
        <output className="ctrl-timestamp-text">
          {seconds.toFixed(1)} / {duration.toFixed(1)} s
        </output>

        {/* Volume / Mute Button */}
        <button
          type="button"
          className="ctrl-action-btn icon-btn"
          onClick={() => {
            const next = !muted;
            setMuted(next);
            if (audioRef.current) audioRef.current.muted = next;
          }}
          title={muted ? "Unmute narration" : "Mute narration"}
          aria-label={muted ? "Unmute narration" : "Mute narration"}
        >
          {muted ? "🔇" : "🔊"}
        </button>

        {/* Fullscreen Button */}
        <button
          type="button"
          className="ctrl-action-btn icon-btn"
          onClick={toggleFullscreen}
          title="Fullscreen"
          aria-label="Toggle fullscreen"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            width="16"
            height="16"
          >
            <polyline points="15 3 21 3 21 9" />
            <polyline points="9 21 3 21 3 15" />
            <line x1="21" y1="3" x2="14" y2="10" />
            <line x1="3" y1="21" x2="10" y2="14" />
          </svg>
        </button>
      </div>

      {/* Quick Scene Info Card */}
      <div className="scene-quick-summary-grid">
        <div className="quick-summary-col">
          <div className="quick-row">
            <span className="quick-label">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                width="14"
                height="14"
              >
                <rect x="2" y="3" width="20" height="14" rx="2" />
                <line x1="8" y1="21" x2="16" y2="21" />
                <line x1="12" y1="17" x2="12" y2="21" />
              </svg>
              <span>On screen</span>
            </span>
            <p className="quick-desc">
              {sketch?.description ||
                `${STYLE_LABELS[styleOf(activeScene?.visual?.template) ?? "diagram"] || "Scene diagram"}. ${activeScene?.title || ""}`}
            </p>
          </div>

          <div className="quick-row">
            <span className="quick-label">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                width="14"
                height="14"
              >
                <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
                <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                <line x1="12" y1="19" x2="12" y2="23" />
                <line x1="8" y1="23" x2="16" y2="23" />
              </svg>
              <span>Narration</span>
            </span>
            <p className="quick-desc narration-preview-text">
              {clip?.narration ||
                activeScene?.narration.text ||
                "No narration written for this shot."}
            </p>
          </div>
        </div>

        <div className="quick-summary-col right-metrics">
          <div className="metric-box">
            <span className="metric-label">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                width="14"
                height="14"
              >
                <circle cx="12" cy="12" r="10" />
                <polyline points="12 6 12 12 16 14" />
              </svg>
              <span>Duration</span>
            </span>
            <span className="metric-val">
              {clip
                ? `${clip.start_s.toFixed(1)} – ${clip.end_s.toFixed(1)} s (${clip.duration_s.toFixed(1)} s)`
                : activeScene
                  ? `${activeScene.narration.start.toFixed(1)} – ${activeScene.narration.end.toFixed(1)} s (${(activeScene.narration.end - activeScene.narration.start).toFixed(1)} s)`
                  : `${duration.toFixed(1)} s`}
            </span>
          </div>

          <div className="metric-box">
            <span className="metric-label">
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                width="14"
                height="14"
              >
                <polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2" />
              </svg>
              <span>Type</span>
            </span>
            <span className="metric-val">
              {view === "animation"
                ? "Detailed animation"
                : view === "frame"
                  ? "Preview frame"
                  : "Motion sketch"}
            </span>
          </div>
        </div>
      </div>

      {/* Notice Banner */}
      <div className="sketch-info-notice-pill">
        <span className="info-badge-icon" aria-hidden="true">
          ℹ
        </span>
        <span>
          {view === "animation"
            ? "This plays the scene's detailed animation. Review its motion and any QA findings before choosing it."
            : view === "frame"
              ? "This scene has no detailed animation yet; showing its rendered preview frame."
              : "This scene has no detailed animation yet; showing its motion sketch."}
        </span>
      </div>

      {/* Caption for accessibility */}
      <p className="storyboard-caption visually-hidden">{clip?.narration}</p>
    </section>
  );
}

/** What a scene picture is doing, in words an author understands. */
export function plainPreviewStatus(preview?: Preview): string {
  switch (preview?.status) {
    case undefined:
      return "Waiting for the scene to be saved…";
    case "queued":
      return "Waiting to draw…";
    case "running":
    case "leased":
      return "Drawing…";
    case "rendered":
      return "Ready";
    case "unsupported":
      return "Can't be drawn yet";
    case "failed":
    case "cancelled":
    case "expired":
      return "Couldn't draw this scene; it will retry when you change it.";
    default:
      return "Working…";
  }
}
