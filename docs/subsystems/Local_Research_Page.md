# Local research page (Task 4.8)

`packages/page` exports the shared `ResearchPage` React article and
`renderPage(spec, context?) -> string`. Both use the same component tree. React
and react-dom are pinned to the Studio's 18.3.1. The static export includes a
complete HTML document, inline CSS, a restrictive CSP, and no scripts, embedded
media, external styles, fonts, images, frames or automatic requests.

## Preview integration

Import `ResearchPage`, `PAGE_CSS` and the `PageContext` type from
`packages/page/src/index.ts` (also exported as `@menumotion/page`). Mount
`<ResearchPage spec={project.page} context={{ evidence: project.evidence }} />`
and include `PAGE_CSS` in the preview document. The lead owns Page tab wiring;
no Studio UI or API routes were changed. The optional API endpoint is skipped.

The exported section components cover abstract, text, video, lab and figure.
Media currently uses accessible static placeholders with captions and optional
navigation links. There are no pretend playback or lab controls. Figure assets
are also represented by placeholders/links to keep this first export entirely
self-contained. Asset embedding and actual media wiring belong to later work.
Artifact names and hashes never become URLs automatically; callers must supply
explicitly authorized links. `public_files` is deliberately not exposed by this
renderer: public manifest and download selection remain publication work.

## Presentation context (does not change stored contracts)

The renderer accepts an optional JSON-compatible context:

```json
{
  "media": {
    "2": { "caption": "Video caption and transcript", "url": "./video.mp4" },
    "3": { "caption": "Lab assumptions", "url": "https://lab.example.org/" }
  },
  "sources": [
    {
      "evidence_id": "claim-1",
      "anchor": { "artifact_hash": "<64 hex characters>", "page": 3, "quote": "Source text" }
    }
  ],
  "citations": [{ "id": "claim-2", "text": "Author, title", "url": "https://example.org/paper" }]
}
```

`media` uses zero-based section indexes; regenerate it when sections are reordered.
Caption precedence: context caption, section text, explicit unavailable caption.
There is no dedicated caption field in the shared contract. Context may also
carry a full `evidence` EvidencePack. Citation resolution uses spec citations,
then context citations, then section evidence IDs resolved through `sources` or
`evidence.items`. Explicit source refs take precedence over evidence pack anchors.
Page anchors include artifact hash, page and quote; dataset anchors include hash
and columns. IDs are deduplicated and linked to renderer-generated numeric DOM
IDs. Unresolved IDs remain visible as missing references. No citation or license
is invented: empty metadata is explicitly reported. Planner assembly currently
produces empty citation/license lists, so pass the revision evidence pack.

The banner is always part of `ResearchPage`, outside section copy. It always
says “Draft — not reviewed” and additionally displays `PageSpec.status`, including
synthetic fixture and preprint warnings. `peer_reviewed` describes source status,
not approval of the generated page. The contract has no page approval field;
this slice cannot infer publication approval. There is no hide/override prop.

## Sanitization

Every manuscript/context string is a React text child or escaped attribute.
There is no HTML/Markdown parser, raw HTML injection or generated CSS. Links are
navigation only, limited to HTTPS without credentials or relative paths,
queries and fragments. Other schemes, protocol-relative URLs, whitespace,
control characters, backslashes, angle brackets and quote-breaking payloads
are rejected. Rejected links retain their labels as plain text. Nothing fetches
remote content. Callers must supply contract-valid PageSpec/context data; the CLI
is a local render utility, not a replacement for persisted contract validation.
No shared types, Python models or revision hashes were changed.

## Verify

```sh
pnpm test
pnpm typecheck
pnpm lint
pnpm --filter @menumotion/page typecheck
pnpm --filter @menumotion/page lint
# SPEC contains a PageSpec, not an enclosing ProjectSpec. OUT must not exist.
make page-render SPEC=/tmp/page.json OUT=/tmp/research.html CONTEXT=/tmp/context.json
# CONTEXT is optional. Open /tmp/research.html directly in a browser.
```

Vitest tests are in `packages/page/tests/page.spec.ts`; the root `pnpm test` runs
them after the existing Node suite. Root TypeScript and Prettier checks include
all new code. Tests assert preview/export tree equality, every section kind,
caption/link fallbacks, evidence anchors (including the shared project fixture),
licenses, mandatory status for every enum value, injection escaping, URL policy,
CLI output and refusal to overwrite files. They use no snapshots or network.

For live verification, the lead should wire the Page tab with the same component,
CSS and revision evidence, compare preview and exported HTML visually, inspect
keyboard navigation/mobile layout, and confirm the browser network log stays
empty until an explicit navigation link is activated. No live stack is required
for this slice's tests; approval, publication rights and actual media remain
later gates.

## Lane validation (2026-11-11)

- `pnpm test`: existing five Node test files and 30 Vitest tests passed.
- `pnpm typecheck`, `pnpm lint`, package typecheck and package lint: passed.
- `env -u PYTHONPATH UV_OFFLINE=1 uv run --locked --all-packages pytest`:
  613 passed, 151 skipped; existing Starlette/httpx deprecation warning. The
  sandboxed TestClient run stalled and was stopped; the successful offline run
  used sandbox escalation. No Docker or live integration checks were enabled.
- `uv run --locked --all-packages ruff check .`, `ruff format --check .`,
  `mypy`: passed (local writable UV cache, offline).
- `make page-render` with the shared fixture's PageSpec: passed, producing
  `/tmp/menumotion-research-page-preview.html`; `git diff --check`: passed.

All dependencies came from existing local caches, including Vitest 5.0.5.
