import type {
  PageSection,
  ProjectSpec,
} from "../../../../packages/spec-types/src/generated.ts";
import { LabChapterRail, LabStoryboard } from "../LabStoryboard.tsx";
import { LabThumbnails } from "../LabThumbnails.tsx";
import { LabPreview } from "../LabPreview.tsx";
import { PagePreview } from "../PagePreview.tsx";
import { TextField } from "./FormControls.tsx";

type Lab = NonNullable<ProjectSpec["lab"]>;

export function LabItems({
  lab,
  evidence,
  selectedId,
  locked,
  projectUrl,
  savedVersion,
  onChangeLab,
  onSelectChapter,
  onPreviewChapter,
  onOpenChapter,
}: {
  lab: ProjectSpec["lab"];
  evidence: ProjectSpec["evidence"];
  selectedId: string;
  locked: boolean;
  projectUrl: string;
  savedVersion: number;
  onChangeLab: (lab: Lab) => void;
  onSelectChapter: (id: string) => void;
  onPreviewChapter: (id: string) => void;
  onOpenChapter: (id: string) => void;
}) {
  return (
    <>
      {!lab && <p>No lab in this revision.</p>}
      {lab && (
        <LabChapterRail
          lab={lab}
          evidence={evidence}
          selectedId={selectedId}
          locked={locked}
          onChange={onChangeLab}
          onSelect={onSelectChapter}
          onPreview={onPreviewChapter}
        />
      )}
      {lab && (
        <LabThumbnails
          projectUrl={projectUrl}
          savedVersion={savedVersion}
          onOpen={onOpenChapter}
        />
      )}
    </>
  );
}

export function LabStage({
  lab,
  evidence,
  previewChapter,
  projectUrl,
}: {
  lab: ProjectSpec["lab"];
  evidence: ProjectSpec["evidence"];
  previewChapter: string | null;
  projectUrl: string;
}) {
  if (!lab) return null;
  const activeChapterId = previewChapter ?? lab.chapters[0]?.id;
  if (!activeChapterId) return null;
  return (
    <div className="lab-stage">
      <LabPreview
        lab={lab}
        chapter={activeChapterId}
        projectUrl={projectUrl}
        evidence={evidence}
      />
    </div>
  );
}

export function LabInspector({
  lab,
  evidence,
  selectedId,
  onChangeLab,
}: {
  lab: ProjectSpec["lab"];
  evidence: ProjectSpec["evidence"];
  selectedId: string;
  previewChapter?: string | null;
  projectUrl?: string;
  onChangeLab: (lab: Lab) => void;
}) {
  return (
    <>
      {lab && (
        <LabStoryboard
          lab={lab}
          evidence={evidence}
          selectedId={selectedId}
          onChange={onChangeLab}
        />
      )}
    </>
  );
}

export function PageStage({
  document,
}: {
  document: ProjectSpec;
  projectUrl?: string;
}) {
  return (
    <div className="page-stage">
      <PagePreview document={document} />
    </div>
  );
}

export function PageItems({
  sections,
  sectionIndex,
  onSelect,
}: {
  sections: PageSection[];
  sectionIndex: number;
  onSelect: (index: number) => void;
}) {
  return (
    <ol className="scene-list">
      {sections.map((item, index) => (
        <li key={index} className={index === sectionIndex ? "selected" : ""}>
          <button
            className="item-select"
            aria-pressed={index === sectionIndex}
            onClick={() => onSelect(index)}
          >
            {item.title || item.kind}
          </button>
        </li>
      ))}
    </ol>
  );
}

export function PageInspector({
  document,
  section,
  onUpdatePage,
  onUpdateSection,
}: {
  document: ProjectSpec;
  section: PageSection | undefined;
  onUpdatePage: (title: string) => void;
  onUpdateSection: (change: Partial<PageSection>) => void;
}) {
  return (
    <>
      <h2>Page inspector</h2>
      <TextField
        label="Page title"
        value={document.page.title}
        onChange={onUpdatePage}
      />
      {section ? (
        <>
          <p className="muted">Section kind: {section.kind}</p>
          <TextField
            label="Section title"
            value={section.title}
            onChange={(title) => onUpdateSection({ title })}
          />
          <TextField
            label="Section text"
            multiline
            value={section.text ?? ""}
            onChange={(text) => onUpdateSection({ text })}
          />
        </>
      ) : (
        <p>No sections in this revision.</p>
      )}
    </>
  );
}
