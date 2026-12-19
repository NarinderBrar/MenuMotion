import { useEffect, useState } from "react";
import { request } from "./logic.ts";
import { subscribeProjectEvents } from "./project-events.ts";
import type { Job } from "./production-status.ts";
import type { SceneOutcome } from "./scene-previews.ts";

export interface ProductionRun {
  id: string;
  status: string;
  composition_job: Job | null;
  scenes: Record<string, (Job | null)[]>;
}
export interface Production {
  scene_outcomes?: (SceneOutcome & { scene_id: string })[];
  outcome_draft_version?: number | null;
  project_status?: string;
  runs: ProductionRun[];
  candidates: { id: string; content_hash: string }[];
}

export function useProduction(project: string) {
  const root = `/v1/projects/${encodeURIComponent(project)}`;
  const [production, setProduction] = useState<Production | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (!project) return;
    let active = true;
    let pending = false;
    async function load() {
      if (pending || !active) return;
      pending = true;
      try {
        let value = await request<Production>(`${root}/production`);
        if (!value.project_status) {
          const metadata = await request<{ status: string }>(root);
          value = { ...value, project_status: metadata.status };
        }
        if (active) {
          setProduction(value);
          setError("");
        }
      } catch (reason) {
        if (active)
          setError(
            reason instanceof Error
              ? reason.message
              : "Could not load render progress.",
          );
      } finally {
        pending = false;
      }
    }
    void load();
    const stop = subscribeProjectEvents(
      project,
      [
        "production_progress",
        "job.changed",
        "job_progress",
        "scene_complete",
        "candidate_ready",
        "job_failed",
      ],
      () => void load(),
    );
    const timer = setInterval(() => void load(), 3000);
    return () => {
      active = false;
      stop();
      clearInterval(timer);
    };
  }, [project, root, revision]);
  return {
    root,
    production,
    error,
    refresh: () => setRevision((value) => value + 1),
  };
}
