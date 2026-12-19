import type { ProjectSpec } from "../../../packages/spec-types/src/generated.ts";
import { ResearchPage } from "../../../packages/page/src/components.ts";
import "./page-preview.css";

/** Task 4.8 preview: the same component tree the static export renders, with the
 * same styles (scoped copy of PAGE_CSS), on the current draft. Text only; links are
 * the renderer's allowlisted navigation links. */
export function PagePreview({ document }: { document: ProjectSpec }) {
  return (
    <details className="page-preview-panel" open>
      <summary>Research page preview</summary>
      <div className="page-preview" data-testid="page-preview">
        <ResearchPage
          spec={document.page}
          context={{ evidence: document.evidence }}
        />
      </div>
    </details>
  );
}
