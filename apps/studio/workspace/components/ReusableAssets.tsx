import type { EditorState } from "../logic.ts";
import "./reusable-assets.css";

interface Measurement {
  requirement_id: string;
  status: "pass" | "fail" | "insufficient_evidence";
  observed?: number | null;
  expected?: number | null;
  note?: string;
}
interface Requirement {
  id: string;
  kind: string;
  part: string;
  measure?: string | null;
  value?: number | null;
  evidence_ids?: string[];
}
interface AssetRecord {
  id: string;
  identity: string;
  status: "ready" | "failed";
  reason?: string;
  scenes?: string[];
  spec: {
    subject: string;
    kind: string;
    status: "source_derived" | "computed" | "illustrative";
    unit: string;
    parts: { name: string; role: string }[];
    requirements: Requirement[];
    missing?: string[];
  };
  report?: {
    asset_sha256: string;
    size: number[];
    triangles: number;
    measurements: Measurement[];
    complete: boolean;
    passed: boolean;
  };
  views?: { name: string; sha256: string }[];
}

const statusText: Record<Measurement["status"], string> = {
  pass: "Pass",
  fail: "Fail",
  insufficient_evidence: "Not visible / not measurable",
};
const scientificText = {
  source_derived: "Source-derived values",
  computed: "Computed",
  illustrative: "Illustrative (no sourced dimensions)",
};
const viewNames = ["Overall", "Side", "Along the axis", "End close-up"];

/** Reusable 3D assets (plan Phase 7): built once, measured, and shared by scenes. */
export function ReusableAssets({ state }: { state: EditorState }) {
  const storyboard = state.document.storyboard as unknown as {
    assets?: AssetRecord[];
    scenes: {
      id: string;
      visual?: { params?: { assets?: { asset_id: string }[] } };
    }[];
  };
  const assets = storyboard.assets ?? [];
  if (!assets.length) return null;
  const pid = encodeURIComponent(state.document.project_id);
  return (
    <details className="reusable-assets-panel">
      <summary>Reusable 3D assets ({assets.length})</summary>
      {assets.map((asset) => {
        const users = storyboard.scenes
          .filter((scene) =>
            (scene.visual?.params?.assets ?? []).some(
              (item) => item.asset_id === asset.id,
            ),
          )
          .map((scene) => scene.id);
        const results = new Map(
          (asset.report?.measurements ?? []).map((m) => [m.requirement_id, m]),
        );
        return (
          <section key={asset.id} aria-label={`Asset ${asset.spec.subject}`}>
            <h3>
              {asset.spec.subject}{" "}
              <span className={`asset-status asset-${asset.status}`}>
                {asset.status === "ready" ? "Ready" : "Not usable"}
              </span>
            </h3>
            <p>
              {scientificText[asset.spec.status]} · unit {asset.spec.unit} ·{" "}
              {asset.spec.parts.map((p) => p.name).join(", ")}
              {asset.report &&
                ` · ${asset.report.triangles.toLocaleString()} triangles`}
            </p>
            <p>
              Used by:{" "}
              {users.length
                ? users.join(", ")
                : "no scene yet (scenes use it after generation)"}
            </p>
            {asset.reason && <p role="status">{asset.reason}</p>}
            <table>
              <caption>
                Measured on the exported file
                {asset.report && !asset.report.complete
                  ? " (incomplete: some checks could not be measured)"
                  : ""}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Check</th>
                  <th scope="col">Expected</th>
                  <th scope="col">Observed</th>
                  <th scope="col">Result</th>
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody>
                {asset.spec.requirements.map((requirement) => {
                  const result = results.get(requirement.id);
                  return (
                    <tr key={requirement.id}>
                      <th scope="row">
                        {requirement.part} ·{" "}
                        {requirement.measure ?? requirement.kind}
                      </th>
                      <td>{requirement.value ?? "—"}</td>
                      <td>{result?.observed ?? result?.note ?? "—"}</td>
                      <td>
                        {result ? statusText[result.status] : "Not built"}
                      </td>
                      <td>
                        {requirement.evidence_ids?.length
                          ? requirement.evidence_ids.join(", ")
                          : "Illustrative"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {(asset.spec.missing ?? []).length > 0 && (
              <ul>
                {(asset.spec.missing ?? []).map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            )}
            {(asset.views ?? []).length > 0 && (
              <div className="asset-views">
                {(asset.views ?? []).map((view, index) => (
                  <figure key={view.sha256}>
                    <img
                      src={`/v1/projects/${pid}/scene-review/by-hash/${encodeURIComponent(view.sha256)}`}
                      alt={`${asset.spec.subject}: ${viewNames[index] ?? view.name} inspection view`}
                      loading="lazy"
                    />
                    <figcaption>{viewNames[index] ?? view.name}</figcaption>
                  </figure>
                ))}
              </div>
            )}
            {asset.report && (
              <p className="asset-identity">
                Asset file {asset.report.asset_sha256.slice(7, 19)} · version{" "}
                {asset.identity.slice(7, 19)}
              </p>
            )}
          </section>
        );
      })}
    </details>
  );
}
