import type {
  LabSpec,
  ProjectSpec,
} from "../../../packages/spec-types/src/generated.ts";
import { readResult } from "../../../packages/lab-runtime/src/index.ts";
import type { Results } from "../../../packages/lab-runtime/src/explorer.ts";

export async function loadLabResults(
  projectUrl: string,
  lab: LabSpec,
  evidence: ProjectSpec["evidence"],
  signal: AbortSignal,
): Promise<Results> {
  if (
    lab.mode === "reviewed_simulation" &&
    lab.template === "feedback_delay_lab@1"
  )
    return {};
  const response = await fetch(`${projectUrl}/results`, {
    cache: "no-store",
    signal,
  });
  if (!response.ok)
    throw new Error(
      `Canonical results unavailable (${response.status}). Ask the project owner to build results.`,
    );
  const payload = (await response.json()) as {
    results?: Record<string, { name: string; sha256: string }>;
  };
  if (!payload.results || typeof payload.results !== "object")
    throw new Error("Invalid results map.");
  const results: Results = Object.create(null) as Results;
  const decoded = new Map<string, ReturnType<typeof readResult>>();
  for (const id of new Set(lab.charts.map((chart) => chart.dataset_id))) {
    const ref = payload.results[id];
    const source = evidence.items.find(
      (item) => item.id === id && item.kind === "dataset",
    );
    if (
      !source ||
      source.kind !== "dataset" ||
      !["recorded_data", "model_output"].includes(source.evidence_label)
    )
      throw new Error(`Dataset ${id} has no supported evidence label.`);
    if (!ref || !/^sha256:[0-9a-f]{64}$/.test(ref.sha256))
      throw new Error(
        `Canonical results missing for ${id}. Ask the project owner to build results.`,
      );
    let result = decoded.get(ref.sha256);
    if (!result) {
      const artifact = await fetch(
        `${projectUrl}/results/${encodeURIComponent(ref.sha256)}`,
        { cache: "no-store", signal },
      );
      if (!artifact.ok)
        throw new Error(`Result download failed (${artifact.status}).`);
      if (
        Number(artifact.headers.get("content-length")) >
        128 * 1024 * 1024 + 65536
      )
        throw new Error("Result artifact is too large.");
      const bytes = new Uint8Array(await artifact.arrayBuffer());
      // Both content address and source identity must match before sending data.
      const digest = new Uint8Array(
        await crypto.subtle.digest("SHA-256", bytes),
      );
      const hash =
        "sha256:" +
        Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join(
          "",
        );
      if (hash !== ref.sha256)
        throw new Error("Result artifact checksum differs.");
      result = readResult(bytes);
      decoded.set(ref.sha256, result);
    }
    if (result.metadata.dataset_hash !== source.source.dataset_hash)
      throw new Error(`Result source differs for ${id}.`);
    results[id] = {
      label: source.evidence_label as "recorded_data" | "model_output",
      units: Object.fromEntries(
        Object.entries(result.metadata.columns).map(([name, column]) => [
          name,
          column.unit,
        ]),
      ),
      columns: Object.fromEntries(
        Object.entries(result.columns).map(([name, column]) => [
          name,
          Array.from(column as ArrayLike<number | string>),
        ]),
      ) as Results[string]["columns"],
    };
  }
  return results;
}
