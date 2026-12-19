import { useEffect, useState } from "react";
import { ApiError, request } from "../api.ts";

type Release = {
  version: number;
  status: string;
  current: boolean;
  created_at: string;
  url: string | null;
};
type Releases = { url: string | null; releases: Release[] };

/** Publish the approved video (plan 5.4, local): numbered releases, one live. */
export function ReleasePanel({
  root,
  approved,
}: {
  root: string;
  approved: boolean;
}) {
  const [state, setState] = useState<Releases | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    void request<Releases>(`${root}/releases`)
      .then(setState)
      .catch(() => undefined);
  }, [root]);

  async function act(path: string) {
    setBusy(true);
    setError("");
    try {
      setState(await request<Releases>(`${root}${path}`, "POST", {}));
    } catch (reason) {
      setError(
        reason instanceof ApiError && typeof reason.detail === "string"
          ? reason.detail
          : "That did not work. Try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  const live = state?.releases.find((release) => release.current);
  return (
    <section className="release-panel" id="publish" aria-label="Publish">
      <h2>Publish</h2>
      {live && state?.url ? (
        <p>
          Live: <a href={state.url}>{window.location.origin + state.url}</a>{" "}
          (version {live.version})
        </p>
      ) : (
        <p className="muted">
          {approved
            ? "Your approved video is ready to publish."
            : "Approve the final version first."}
        </p>
      )}
      <p className="muted">
        Published pages show the video, its captions and the research page text.
        Your source record and approvals stay private. For now the link works on
        this computer only.
      </p>
      <div className="release-actions">
        <button
          type="submit"
          disabled={busy || !approved}
          onClick={() => void act("/publish")}
        >
          {state?.releases.length ? "Publish this version" : "Publish"}
        </button>
        {live && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void act("/unpublish")}
          >
            Unpublish
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {state && state.releases.length > 0 && (
        <ul className="release-list">
          {state.releases.map((release) => (
            <li key={release.version}>
              <span>
                Version {release.version} ·{" "}
                {new Date(release.created_at).toLocaleString()} ·{" "}
                {release.current
                  ? "live"
                  : release.status === "unpublished"
                    ? "unpublished"
                    : "earlier version"}
              </span>
              {release.url && <a href={release.url}>Open</a>}
              {!release.current && (
                <button
                  type="button"
                  className="link-like"
                  disabled={busy}
                  onClick={() =>
                    void act(`/releases/${release.version}/current`)
                  }
                >
                  Make this live
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
