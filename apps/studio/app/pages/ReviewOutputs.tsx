import { useEffect, useState } from "react";
import type { ProjectSpec } from "../../../../packages/spec-types/src/generated.ts";
import { request } from "../api.ts";
import { LabPreview } from "../../workspace/LabPreview.tsx";
import { PagePreview } from "../../workspace/PagePreview.tsx";

/** The approved lab and research page beside the video (plan 5.3.3). */
export function ReviewOutputs({
  root,
  revision,
}: {
  root: string;
  revision: number;
}) {
  const [document, setDocument] = useState<ProjectSpec | null>(null);
  const [tab, setTab] = useState<"lab" | "page">("lab");
  const [chapter, setChapter] = useState("");
  useEffect(() => {
    void request<{ document: ProjectSpec }>(`${root}/revisions/${revision}`)
      .then((value) => {
        setDocument(value.document);
        setChapter(value.document.lab?.chapters[0]?.id ?? "");
        if (!value.document.lab) setTab("page");
      })
      .catch(() => undefined);
  }, [root, revision]);
  if (!document) return null;
  const lab = document.lab;
  return (
    <section className="review-outputs" aria-label="Lab and research page">
      <div className="review-tabs" role="tablist">
        {lab && (
          <button
            type="button"
            role="tab"
            aria-selected={tab === "lab"}
            onClick={() => setTab("lab")}
          >
            Lab
          </button>
        )}
        <button
          type="button"
          role="tab"
          aria-selected={tab === "page"}
          onClick={() => setTab("page")}
        >
          Research page
        </button>
      </div>
      {tab === "lab" && lab && (
        <div className="stack">
          <label>
            Chapter{" "}
            <select
              value={chapter}
              onChange={(event) => setChapter(event.target.value)}
            >
              {lab.chapters.map((item, index) => (
                <option key={item.id} value={item.id}>
                  {index + 1}. {item.title}
                </option>
              ))}
            </select>
          </label>
          <LabPreview
            lab={lab}
            chapter={chapter}
            projectUrl={root}
            evidence={document.evidence}
          />
        </div>
      )}
      {tab === "page" && <PagePreview document={document} />}
    </section>
  );
}
