import { useEffect, useState } from "react";
import { request } from "../logic.ts";
import "./token-usage.css";

interface Totals {
  calls: number;
  failed: number;
  running: number;
  unknown_usage: number;
  retries: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
}
interface Row extends Omit<Totals, "total_tokens"> {
  stage: string;
  prompt_version: string;
  provider: string;
  model: string;
}
interface PurposeRow {
  purpose: string;
  calls: number;
  failed: number;
  unknown_usage: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  total_tokens: number;
}
interface SceneRow {
  scene_id: string;
  title: string;
  status: string;
  label: string;
  adapter: string | null;
  usable: boolean;
  attempts: number;
  own_tokens: number;
  code_tokens: number;
  provider_failed_tokens: number;
}
interface Attribution {
  purposes: PurposeRow[];
  latest_run: (PurposeRow & { since: string; purposes: PurposeRow[] }) | null;
  scenes: SceneRow[];
  shared_scene_tokens: number;
  unlinked_tokens: number;
  assets?: {
    asset_id: string;
    subject: string;
    status: string;
    scientific_status: string;
    tokens: number;
    build_attempts: number;
    used_by: string[];
  }[];
  generation: {
    scenes: number;
    usable_scenes: number;
    code_tokens: number;
    rejected_tokens: number;
    provider_failed_tokens: number;
    tokens_per_usable_scene: number | null;
  };
}
interface Usage {
  prompts: Row[];
  stages: (Totals & { stage: string })[];
  total: Totals;
  simulated: Totals;
  cache_hits: number;
  attribution?: Attribution;
  prompt_drift?: {
    purpose: string;
    recorded: string;
    loaded: string;
    at: string;
  }[];
}

const fmt = (value: number) => value.toLocaleString();
const stageNames: Record<string, string> = {
  ambiguous_roles: "Source classification",
  data_triage: "Data review",
  evidence_pack: "Paper reading and evidence",
  draft_instructions: "Draft instructions",
  figure_analysis: "Figure analysis",
  key_claims: "Key claims",
  combined_plan: "Planning",
  scene_parameters: "Scene generation and repairs",
  lab_spec: "Lab generation",
  page_spec: "Page generation",
  scoped_revision: "Revisions",
  claim_checks: "Claim checks",
  visual_qa: "Visual checks",
};
const stageName = (stage: string) => stageNames[stage] ?? stage;
const purposeNames: Record<string, string> = {
  blender_generation: "Blender code generation",
  manim_generation: "Manim code generation",
  evidence: "Paper reading and evidence",
  planning: "Storyboard planning",
  instructions: "Draft instructions",
  key_claims: "Key claims",
  visual_qa: "Visual checks",
  figure_inventory: "Figure inventory",
  figure_analysis: "Figure analysis",
  style: "Visual style",
  scene_repair: "Scene repairs",
  revision: "Revisions",
  lab_generation: "Lab generation",
  asset_spec: "Reusable asset specification",
  asset_build: "Reusable asset construction",
};
const purposeName = (purpose: string) =>
  purposeNames[purpose] ?? stageName(purpose);
const adapterNames: Record<string, string> = {
  blender_code: "Blender",
  manim_code: "Manim",
};

function PurposeTable({
  rows,
  caption,
}: {
  rows: PurposeRow[];
  caption: string;
}) {
  return (
    <div className="token-usage-scroll">
      <table>
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Work</th>
            <th scope="col">Attempts</th>
            <th scope="col">Failed</th>
            <th scope="col">Input</th>
            <th scope="col">Output</th>
            <th scope="col">Total</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.purpose}>
              <th scope="row">{purposeName(row.purpose)}</th>
              <td>{fmt(row.calls)}</td>
              <td>{fmt(row.failed)}</td>
              <td>{fmt(row.input_tokens)}</td>
              <td>{fmt(row.output_tokens)}</td>
              <td>{fmt(row.total_tokens)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AttributionDetails({ value }: { value: Attribution }) {
  const generation = value.generation;
  const latest = value.latest_run;
  return (
    <>
      <PurposeTable
        rows={value.purposes}
        caption="Usage by purpose (planning-stage calls split by what they did)"
      />
      {latest && (
        <details>
          <summary>
            Latest storyboard run: {fmt(latest.total_tokens)} tokens
          </summary>
          <p>
            Calls since the latest storyboard plan started (
            {new Date(latest.since).toLocaleString()}). Earlier paper reading
            and evidence are not repeated here.
          </p>
          <PurposeTable
            rows={latest.purposes}
            caption="Latest storyboard run by purpose"
          />
        </details>
      )}
      {generation.scenes > 0 && (
        <>
          <p>
            Scene code generation: {fmt(generation.code_tokens)} tokens for{" "}
            {fmt(generation.scenes)} scenes · {fmt(generation.usable_scenes)}{" "}
            usable · {fmt(generation.rejected_tokens)} spent on candidates that
            are not usable · {fmt(generation.provider_failed_tokens)} on failed
            provider attempts.
          </p>
          <p>
            Tokens per usable generated scene:{" "}
            {generation.tokens_per_usable_scene === null
              ? "unavailable (no usable generated scene yet)"
              : fmt(generation.tokens_per_usable_scene)}
          </p>
        </>
      )}
      {(value.assets ?? []).length > 0 && (
        <div className="token-usage-scroll">
          <table>
            <caption>
              Reusable 3D assets: each build is counted once, however many
              scenes reuse it
            </caption>
            <thead>
              <tr>
                <th scope="col">Asset</th>
                <th scope="col">Status</th>
                <th scope="col">Builds</th>
                <th scope="col">Used by</th>
                <th scope="col">Tokens</th>
              </tr>
            </thead>
            <tbody>
              {(value.assets ?? []).map((row) => (
                <tr key={row.asset_id}>
                  <th scope="row">{row.subject}</th>
                  <td>
                    {row.status === "ready" ? "Ready" : "Not usable"} ·{" "}
                    {row.scientific_status.replace("_", "-")}
                  </td>
                  <td>{fmt(row.build_attempts)}</td>
                  <td>
                    {row.used_by.length ? row.used_by.join(", ") : "None"}
                  </td>
                  <td>{fmt(row.tokens)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {value.scenes.length > 0 && (
        <details>
          <summary>Scene breakdown</summary>
          <div className="token-usage-scroll">
            <table>
              <caption>
                Tokens linked to each current scene. Work shared by several
                scenes ({fmt(value.shared_scene_tokens)} tokens) is counted
                once, not per scene.
              </caption>
              <thead>
                <tr>
                  <th scope="col">Scene</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Code</th>
                  <th scope="col">Failed attempts</th>
                  <th scope="col">Scene total</th>
                </tr>
              </thead>
              <tbody>
                {value.scenes.map((row) => (
                  <tr key={row.scene_id}>
                    <th scope="row">
                      {row.scene_id} · {row.title}
                      {row.adapter && (
                        <>
                          <br />
                          {adapterNames[row.adapter] ?? row.adapter}
                        </>
                      )}
                    </th>
                    <td>{row.label || row.status}</td>
                    <td>{fmt(row.code_tokens)}</td>
                    <td>{fmt(row.provider_failed_tokens)}</td>
                    <td>{fmt(row.own_tokens)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            {fmt(value.unlinked_tokens)} tokens belong to project-level work or
            earlier drafts and are not linked to a current scene.
          </p>
        </details>
      )}
    </>
  );
}

export function TokenUsage({ projectId }: { projectId: string }) {
  const [open, setOpen] = useState(false);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState("");
  const [updated, setUpdated] = useState("");
  useEffect(() => {
    setUsage(null);
    setError("");
    setUpdated("");
    if (!open) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function refresh() {
      try {
        const value = await request<Usage>(
          `/v1/projects/${encodeURIComponent(projectId)}/llm/usage`,
        );
        if (active) {
          setUsage(value);
          setError("");
          setUpdated(new Date().toLocaleTimeString());
        }
      } catch (reason: unknown) {
        if (active)
          setError(
            reason instanceof Error ? reason.message : "Usage unavailable.",
          );
      } finally {
        if (active) timer = setTimeout(() => void refresh(), 5000);
      }
    }
    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [open, projectId]);

  return (
    <details
      className="project-token-usage"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.currentTarget.open = false;
          event.currentTarget.querySelector("summary")?.focus();
        }
      }}
    >
      <summary>Token usage</summary>
      <div className="token-usage-panel">
        <div className="token-usage-heading">
          <h2>Paper-to-video token usage</h2>
          <button type="button" onClick={() => setOpen(false)}>
            Close
          </button>
        </div>
        <p>
          Project lifetime, from paper review through final output. Includes
          earlier runs, retries, repairs, and revisions for every output.
          Uploading files and rendering video do not themselves use LLM tokens.
        </p>
        {error && <p role="alert">{error} Retrying automatically.</p>}
        {!usage && !error && <p role="status">Loading…</p>}
        {usage && (
          <>
            <p className="token-usage-total">
              <strong>{fmt(usage.total.total_tokens)} tokens</strong> ·{" "}
              {fmt(usage.total.input_tokens)} input ·{" "}
              {fmt(usage.total.output_tokens)} output
            </p>
            <p>
              {fmt(usage.total.calls)} attempts · {fmt(usage.total.retries)}{" "}
              retries / fallbacks · {fmt(usage.total.failed)} failed ·{" "}
              {fmt(usage.total.running)} running · {fmt(usage.cache_hits)} saved
              responses reused
            </p>
            <p>
              Input includes {fmt(usage.total.cache_read_tokens)} cache reads
              and {fmt(usage.total.cache_write_tokens)} cache writes, counted
              once.
            </p>
            {usage.prompt_drift && usage.prompt_drift.length > 0 && (
              <p role="alert">
                The dispatcher used older prompts than this Studio has loaded (
                {usage.prompt_drift
                  .map(
                    (row) =>
                      `${purposeName(row.purpose)}: ${row.recorded}, expected ${row.loaded}`,
                  )
                  .join("; ")}
                ). Restart the dispatcher before comparing runs.
              </p>
            )}
            {(usage.total.unknown_usage > 0 || usage.total.running > 0) && (
              <p role="status">
                Totals are incomplete: {fmt(usage.total.unknown_usage)} attempts
                have no confirmed usage and {fmt(usage.total.running)} are still
                running. Missing counts are not estimated.
              </p>
            )}
            {usage.total.calls === 0 ? (
              <p>No real model calls recorded yet.</p>
            ) : (
              <>
                <div className="token-usage-scroll">
                  <table>
                    <caption>
                      Usage by workflow stage, highest usage first
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Stage</th>
                        <th scope="col">Attempts</th>
                        <th scope="col">Input</th>
                        <th scope="col">Output</th>
                        <th scope="col">Total</th>
                        <th scope="col">Share</th>
                      </tr>
                    </thead>
                    <tbody>
                      {usage.stages.map((row) => (
                        <tr key={row.stage}>
                          <th scope="row">{stageName(row.stage)}</th>
                          <td>{fmt(row.calls)}</td>
                          <td>{fmt(row.input_tokens)}</td>
                          <td>{fmt(row.output_tokens)}</td>
                          <td>{fmt(row.total_tokens)}</td>
                          <td>
                            {usage.total.total_tokens
                              ? (
                                  (row.total_tokens /
                                    usage.total.total_tokens) *
                                  100
                                ).toFixed(1)
                              : "0"}
                            %
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {usage.attribution && (
                  <AttributionDetails value={usage.attribution} />
                )}
                <details>
                  <summary>Prompt and model breakdown</summary>
                  <div className="token-usage-scroll">
                    <table>
                      <caption>
                        Every prompt and model, including failed attempts
                      </caption>
                      <thead>
                        <tr>
                          <th scope="col">Stage / prompt</th>
                          <th scope="col">Provider / model</th>
                          <th scope="col">Attempts</th>
                          <th scope="col">Failed</th>
                          <th scope="col">Unknown</th>
                          <th scope="col">Input</th>
                          <th scope="col">Output</th>
                        </tr>
                      </thead>
                      <tbody>
                        {usage.prompts.map((row) => (
                          <tr
                            key={`${row.stage}/${row.prompt_version}/${row.provider}/${row.model}`}
                          >
                            <th scope="row">
                              {stageName(row.stage)}
                              <br />
                              {row.prompt_version}
                            </th>
                            <td>
                              {row.provider}
                              <br />
                              {row.model}
                            </td>
                            <td>{fmt(row.calls)}</td>
                            <td>{fmt(row.failed)}</td>
                            <td>{fmt(row.unknown_usage)}</td>
                            <td>{fmt(row.input_tokens)}</td>
                            <td>{fmt(row.output_tokens)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </details>
              </>
            )}
            {usage.simulated.calls > 0 && (
              <p>
                Excluded from totals: {fmt(usage.simulated.calls)} simulated
                attempts ({fmt(usage.simulated.total_tokens)} synthetic tokens).
              </p>
            )}
            <p className="token-usage-updated">
              Updated {updated}. Refreshes every 5 seconds while open.
              {error && " Showing the last successful update."}
            </p>
          </>
        )}
      </div>
    </details>
  );
}
