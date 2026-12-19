# Manuscript workspace plan

Status: proposed, 2026-11-19. Planning only; runtime behavior is unchanged.

## Product outcome

Replace the author-facing Research page with Manuscript: a workspace that turns an
abstract, rough notes, study details, datasets, figures and references into an editable
scientific draft and a downloadable PDF. A finished manuscript PDF is not required
to start. Manuscript-only projects must work without generating a video or lab.

Users can start with incomplete material. The output must reflect the available
evidence: an abstract alone supports an outline and partial draft, not invented
methods or results. A draft PDF remains available with explicit missing-content
markers. Export does not imply scientific approval or publication readiness.

## Proposed user journey

1. Choose **Create manuscript** or the existing **Upload paper** entry point.
2. Paste an abstract or description and optionally attach notes, data, figures,
   methods and references. Allow text-only starts and later uploads.
3. Review the system's understanding: research question, study type, supplied
   material, proposed sections, and a short list of consequential missing details.
   Save partial work; missing details should not prevent an initial outline.
4. Generate an editable outline and first draft from the supplied material.
5. Edit sections, attach or reorder figures, revise captions, and inspect linked
   sources. Request scoped rewrites with a visible change preview.
6. Preview the typeset PDF, resolve or acknowledge draft issues, and download it.
   Clearly identify the revision used for each PDF.

Suggested workspace: section navigation on the left, editor in the center, and
Sources / Figures / Missing information in a side panel. Offer PDF preview as a
separate view, with a prominent **Build PDF** action and last-build status.

## Inputs and expected behavior

| Input | System behavior |
| --- | --- |
| Abstract or rough description | Extract the objective, propose structure, draft supported sections, identify gaps |
| Methods notes | Organize supplied procedures; ask for absent details instead of completing them |
| CSV data and a data dictionary | Inspect columns, types, units and missingness; propose tables or plots |
| Existing PNG/JPEG figures | Place images, draft captions from supplied descriptions, maintain source links |
| Figure descriptions without assets | Create a figure brief or a visible placeholder; do not manufacture a result image |
| References or source papers | Maintain reference records and source locators; mark unresolved metadata |
| Existing manuscript PDF | Import extracted text and figures into a new editable draft, retaining the original |

V1 uses pasted text/Markdown, CSV, PNG/JPEG, and the existing PDF ingestion path.
Other office formats, arbitrary user code, journal templates, and complex figure
authoring are later extensions. Upload validation must match the supported formats.

## Drafting and scientific behavior

- Default to a general scientific article with Title, Abstract, Introduction,
  Methods, Results, Discussion, Conclusion, References, and declarations as relevant.
  The outline remains editable; do not force experimental sections onto a concept paper.
- Store supplied author assertions separately from values computed from data and
  claims supported by references. Preserve the original source and verification state.
- Bind numeric results to dataset version, columns, units and analysis records.
  Missing values, conflicting sources and unsupported claims remain visible.
- Do not infer statistical tests, exclusions, experimental procedures or causal
  conclusions from a dataset. Require confirmation of material analysis choices.
- Distinguish recorded observations, model output and illustrations throughout.
- Use supplied reference metadata in V1. Any later literature lookup must add
  verifiable source records; generated citations are never evidence.
- Draft missing ethics, funding, authorship and availability information as gaps,
  not plausible declarations. Human authors approve these statements.
- Let users edit and accept proposed changes; a rewrite must not silently replace
  their edits. Changing evidence marks dependent content for review.

## Figures and data

V1 prioritizes placing existing images, ordering them, editing captions, and keeping
figure numbers and cross-references consistent. Store figures by stable ID rather
than section position. Missing images retain a clearly identified placeholder.

A subsequent increment adds deterministic basic plots from CSV data. Users confirm
columns, units, aggregation and uncertainty definitions before computation. Store
the input hash, transformation settings and resulting values with every plot.
Description-only schematics and multi-panel layout tools can follow separately.

## Repository findings and integration

- `packages/page` currently renders `PageSpec` into static HTML. Figures are
  placeholders or explicit links; it is not a manuscript PDF renderer. See
  `docs/subsystems/Local_Research_Page.md`.
- `apps/studio/app/pages/ReviewOutputs.tsx` exposes the Research page tab beside Lab.
  This is one replacement surface, alongside workspace navigation and Check inputs.
- `apps/studio/app/pages/Upload.tsx` starts from uploaded files and video preferences.
  Manuscript creation needs a text-first entry point and its own preferences.
- `services/api/src/menumotion_api/intake_rules.py` raises `missing_manuscript` when
  there is no manuscript source. Make requirements depend on the project workflow;
  keep the existing paper-to-video intake behavior intact.
- `packages/spec-types/python/menumotion_specs/models.py` requires `ProjectSpec.page`
  and a storyboard. A manuscript-only project cannot simply reuse that contract.
- Planner assembly and release copy also use page data. Preserve existing revision
  hashes and release behavior while introducing the new authoring contract.

Use a separate versioned manuscript document initially, linked to the existing
project identity. Keep legacy `PageSpec` readable for old revisions and releases.
If authored content later feeds video/lab planning, freeze an explicitly selected
manuscript revision as input; PDF export alone must not start those workflows.
Decide any eventual shared project-contract migration after this path works.

## Proposed technical design

The structured manuscript is the source of truth. PDF is a derived artifact.

Suggested records:

- `ManuscriptDocument`: project ID, schema version, revision, parent revision,
  title, optional authors, article type, section order and review state.
- `ManuscriptSection`: stable ID, type, editable blocks, source references,
  unresolved issues and generation metadata. Blocks cover text, equations,
  citations, tables and figures; persisted content is validated structured data.
- `SourceRecord`: supplied text or artifact hash, locator, provenance and
  verification state. Source presence and scientific verification are separate.
- `FigureRecord`: stable ID, asset reference or missing-asset state, caption,
  alt text, source records and optional deterministic plot specification.
- `ReferenceRecord`: stable ID, supplied bibliographic metadata and verification state.
- `PdfBuild`: manuscript revision/hash, asset hashes, template/compiler version,
  job status, output artifact and diagnostics.

API operations cover create, read, save revision, propose outline, propose section
rewrite, accept revision, request PDF build and download artifact. Generation tasks
run through a host dispatcher extension; API requests perform deterministic work
and enqueue tasks. Do not insert model calls into the API intake loop.

Use optimistic concurrency for edits. A generation task reads a frozen revision
and returns a proposal; it cannot overwrite subsequent manual changes. PDF jobs
are idempotent for the complete input fingerprint, and exports retain their revision.

Add a deterministic typesetting worker with one controlled article template.
Select the compiler in a bounded offline prototype using a synthetic manuscript
with equations, references, tables and long captions. Record that decision before
implementation; do not assume the current static renderer supplies PDF pagination.
Pin the compiler, fonts and template, and compile with network access disabled,
resource limits, controlled assets and escaped user content. Never execute uploaded
code or model-generated typesetting commands. Restrict downloads to project owners.

PDF preview must display the actual generated PDF. While it builds, the last PDF
can remain available with a clear older-revision label. A failed build reports its
error and preserves the editable draft and previous artifact.

## Phases and task tracker

Update this tracker as implementation progresses. Task IDs remain stable so commits,
issues and handoffs can refer to them. All implementation tasks start as **Not started**;
the existence of this plan does not count as implementation completion.

Allowed statuses: **Not started**, **In progress**, **Blocked**, **Awaiting owner check**,
**Done**, and **Deferred**. For blocked tasks, record the dependency or missing decision
in Notes. For completed tasks, record the relevant commit/PR and verification result.
Use **Awaiting owner check** when code and local checks are complete but the required
Chrome acceptance run is pending. Mark a phase **Done** only when its required tasks
and exit criteria are complete; deferred extensions do not block the first release.

| Phase | Scope | Status | Depends on |
| --- | --- | --- | --- |
| 1 | Authoring foundation | Not started | — |
| 2 | PDF build, preview and download | Not started | Phase 1; compiler prototype can start independently |
| 3 | Assisted drafting and first-release acceptance | Not started | Phases 1–2 |
| 4 | Data analysis and scientific review | Not started | Phase 3 |
| 5 | Extensions | Deferred | Relevant earlier tasks; scope selected separately |

The usable first release is phases 1–3: rough inputs to editable draft to PDF, with
uploaded figures. Automatic analysis and journal-specific submission packages are
follow-on work.

### Phase 1 — Authoring foundation

Exit criteria: a manuscript-only project can be created from text, edited, saved and
reopened with its assets, without requiring a manuscript PDF, video or lab. Existing
paper projects and published revisions remain readable.

| ID | Task and completion criteria | Status | Notes / evidence |
| --- | --- | --- | --- |
| M1.1 | Define manuscript contracts, workflow selection and project linkage; document compatibility with legacy `ProjectSpec` and `PageSpec`. | Not started | |
| M1.2 | Add persistence and migrations for versioned documents, sections, sources, figures and references; include strict model fields and ownership rules. | Not started | Depends on M1.1. |
| M1.3 | Implement create/read/save APIs with revision history and optimistic concurrency; reject stale writes and cross-owner access. | Not started | Depends on M1.2. |
| M1.4 | Add Create manuscript entry with pasted abstract/notes, optional file uploads and manuscript preferences; make intake requirements workflow-specific. | Not started | Depends on M1.3. |
| M1.5 | Build section navigation and structured editing for text, equations, citations, tables and figures; save/reopen preserves content and ordering. | Not started | Depends on M1.3. |
| M1.6 | Add source and asset management: upload supported formats, attach/reorder figures, edit captions/alt text and retain original PDF imports. | Not started | Depends on M1.4–M1.5. |
| M1.7 | Replace author-facing Research page navigation and controls with Manuscript; keep legacy revisions and release rendering compatible. | Not started | Depends on M1.4–M1.6. |
| M1.8 | Complete relevant fake-provider and compatibility checks, `make verify`, required migration/integration checks and runtime rebuild; obtain owner's Chrome create/edit/reopen check. | Not started | Phase 1 acceptance. |

### Phase 2 — PDF build, preview and download

Exit criteria: a manually edited manuscript builds into an owner-accessible PDF with
correct assets, equations, references and pagination. Builds are revision-bound,
repeatable and recoverable after failure.

| ID | Task and completion criteria | Status | Notes / evidence |
| --- | --- | --- | --- |
| M2.1 | Prototype compiler options offline against one synthetic document; record the chosen compiler and evidence for equations, tables, images, references and pagination. | Not started | Can start during Phase 1. |
| M2.2 | Define the controlled article template, supported formatting and document-to-template mapping; pin compiler, fonts and template versions. | Not started | Depends on M2.1 and M1.1. |
| M2.3 | Implement isolated deterministic compilation with escaped content, controlled assets, no network, resource limits and useful diagnostics. | Not started | Depends on M2.2. |
| M2.4 | Add PDF build records, queue/worker integration and complete input fingerprints; duplicate requests reuse matching artifacts and failures support retry. | Not started | Depends on M2.3 and M1.3. |
| M2.5 | Add authorized build/status/download APIs; bind artifacts to the requested revision and prevent stale jobs from replacing newer output. | Not started | Depends on M2.4. |
| M2.6 | Add Build PDF, actual PDF preview, download, progress/error states and an explicit older-revision label for stale output. | Not started | Depends on M2.5. |
| M2.7 | Verify compilation, pagination, ownership, duplicate/stale builds and failure recovery; run required checks/rebuilds and obtain owner's Chrome PDF acceptance. | Not started | Phase 2 acceptance. |

### Phase 3 — Assisted drafting and first release

Exit criteria: rough material can become an editable, evidence-linked draft and PDF.
Missing scientific details stay visible, and generated proposals preserve manual edits.

| ID | Task and completion criteria | Status | Notes / evidence |
| --- | --- | --- | --- |
| M3.1 | Define drafting inputs/outputs, source verification states and missing-information records; distinguish supplied assertions, computed results and reference-backed claims. | Not started | Depends on Phase 1 contracts. |
| M3.2 | Extend host-dispatched tasks for manuscript outline/section proposals from frozen revisions; add fake-provider fixtures without agent-run model calls. | Not started | Depends on M3.1. |
| M3.3 | Add the system-understanding review: research question, supplied materials, editable outline and consequential missing details. | Not started | Depends on M3.2. |
| M3.4 | Implement first-draft generation with section/source links and explicit gaps; abstract-only input must not invent methods, results, declarations or references. | Not started | Depends on M3.2–M3.3. |
| M3.5 | Add scoped rewrites with change preview and explicit acceptance; stale proposals cannot overwrite newer manual edits. | Not started | Depends on M3.4. |
| M3.6 | Track changed sources and mark dependent sections for review; surface unresolved issues in the editor and incomplete-draft PDF output. | Not started | Depends on M3.4 and Phase 2. |
| M3.7 | Run fake-provider checks, `make verify` and required rebuilds; owner runs the full Chrome acceptance journey below, including abstract-only and legacy-project cases. | Not started | First-release gate; depends on Phases 1–2 and M3.1–M3.6. |

### Phase 4 — Data analysis and scientific review

Exit criteria: confirmed analysis choices produce traceable tables/plots, checks expose
numeric and reference inconsistencies, and authors can record scientific review.

| ID | Task and completion criteria | Status | Notes / evidence |
| --- | --- | --- | --- |
| M4.1 | Add CSV inspection and data dictionary editing for column types, units, missingness and evidence labels; preserve dataset versions. | Not started | |
| M4.2 | Add confirmed deterministic transformations and summary tables; store input hashes, settings and computed values without executing uploaded code. | Not started | Depends on M4.1. |
| M4.3 | Add basic plots with confirmed axes, units, aggregation and uncertainty definitions; retain plot provenance and export assets. | Not started | Depends on M4.2. |
| M4.4 | Validate numeric consistency and figure/table/citation numbering and references; report missing assets and unresolved reference metadata. | Not started | Depends on M4.2–M4.3. |
| M4.5 | Add review records for scientific content, authorship and declarations; keep PDF export distinct from submission approval. | Not started | Depends on M4.4. |
| M4.6 | Verify deterministic results and review behavior with fixtures; run required checks/rebuilds and obtain owner's Chrome data-to-PDF acceptance. | Not started | Phase 4 acceptance. |

### Phase 5 — Extensions

These tasks are deliberately deferred. Select and detail each extension before starting;
they do not block the first release.

| ID | Task and completion criteria | Status | Notes / evidence |
| --- | --- | --- | --- |
| M5.1 | Add selected journal templates with controlled versions and template-specific validation. | Deferred | |
| M5.2 | Export editable manuscript source and supplementary files with an asset manifest. | Deferred | |
| M5.3 | Add richer analyses and multi-panel figure composition with explicit provenance. | Deferred | |
| M5.4 | Add source discovery and reference verification with retrievable supporting records. | Deferred | |
| M5.5 | Feed an explicitly selected frozen manuscript revision into video/lab planning. | Deferred | |

### Progress log

Append meaningful completion, blocking and acceptance events here; update task and phase
statuses above in the same change. Do not use the log as a substitute for task status.

| Date | Task(s) | Update | Verification / next action |
| --- | --- | --- | --- |
| 2026-11-19 | Planning | Added phases, stable task IDs, status fields and exit criteria. Implementation has not started. | Start with M1.1; M2.1 can proceed independently. |

## Acceptance and verification

- Text-only creation succeeds without a manuscript PDF, video or lab.
- Abstract-only drafting identifies missing methods/results and exports a clearly
  incomplete draft without fabricating content.
- Supplied text, captions, references and supported equations survive save/reopen
  and PDF export; long text, tables and captions paginate without clipping.
- Each PDF contains the selected revision and correct figure assets; stale jobs
  cannot replace newer output or overwrite manual edits.
- Duplicate build requests reuse the same completed artifact when inputs match.
- Missing assets and broken references produce actionable diagnostics. A failed
  build can be retried without losing edits.
- Old project revisions and published pages remain readable.
- Verify document validation, ownership, concurrent edits, generation proposals,
  deterministic compilation and artifact selection with fake providers only.

During implementation, use `make verify`, rebuild the changed runtime, and have
the owner perform the real-model and end-to-end check in Chrome. After a database
migration, rebuild the API, run `make db-migrate`, then `make integration`.
Do not run a dispatcher or live model calls as an agent.

Owner acceptance run: create a manuscript from a short abstract; attach one CSV
and two figures; generate and edit a section; build and open the PDF; change a
caption and rebuild; reopen the project and confirm the latest revision and PDF.
Repeat with abstract-only input to check the incomplete-draft behavior, then open
an existing paper project to check backward compatibility.

## Planning basis

The local scientific-writing skill informed the evidence provenance and
missing-information rules: `.agents/skills/scientific-writing/SKILL.md`.
No external policy, publication-readiness certification or compiler benchmark is
claimed by this proposal. Compiler selection and detailed schema/API contracts
remain implementation design tasks.
