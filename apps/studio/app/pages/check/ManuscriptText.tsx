import { useEffect, useState } from "react";
import { request } from "../../api.ts";

interface ManuscriptDocument {
  source_id: string;
  path: string;
  pages: { page: number; text: string }[];
}

export function ManuscriptText({ project }: { project: string }) {
  const [documents, setDocuments] = useState<ManuscriptDocument[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    setError(null);
    void request<{ documents: ManuscriptDocument[] }>(
      `/v1/projects/${project}/intake/manuscript`,
    ).then(
      (data) => {
        if (active) setDocuments(data.documents);
      },
      () => {
        if (active) setError("Could not load the manuscript text.");
      },
    );
    return () => {
      active = false;
    };
  }, [project, attempt]);

  return (
    <section className="manuscript-text" aria-label="Detailed manuscript text">
      <h3 className="manuscript-heading">Detailed manuscript text</h3>
      <p className="meta-text">
        Extracted from your uploaded paper. Open a page to read its text;
        equations and tables may appear differently from the original PDF.
      </p>
      {error ? (
        <div role="alert">
          <p>{error}</p>
          <button
            type="button"
            onClick={() => setAttempt((value) => value + 1)}
          >
            Retry loading text
          </button>
        </div>
      ) : documents === null ? (
        <p role="status">Loading manuscript text…</p>
      ) : documents.length === 0 ? (
        <p>No extracted manuscript text is available.</p>
      ) : (
        documents.map((document) => (
          <section key={document.source_id} className="manuscript-document">
            <h4>{document.path}</h4>
            {document.pages.map(({ page, text }, index) => (
              <details
                key={page}
                className="manuscript-text-page"
                open={index === 0}
              >
                <summary>Page {page}</summary>
                <div className="manuscript-page-text">
                  {text.trim() || "No extractable text was found on this page."}
                </div>
              </details>
            ))}
          </section>
        ))
      )}
    </section>
  );
}
