/** Page components and styles without server rendering, for the Studio bundle. */
import { createElement as h } from "react";
import type { ReactNode } from "react";
import type {
  Citation,
  EvidencePack,
  License,
  PageSection,
  PageSpec,
  SourceRef,
} from "../../spec-types/src/generated.ts";

/** Presentation data only: never changes the hashed PageSpec. Indexes are zero based. */
export interface PageContext {
  evidence?: EvidencePack;
  sources?: readonly SourceRef[];
  citations?: readonly Citation[];
  media?: Readonly<Record<number, { caption?: string; url?: string }>>;
}

/** Navigation only. No URLs are used to fetch or embed resources. */
export function safeUrl(value: string | null | undefined): string | undefined {
  if (!value || /[\s\u0000-\u001f\u007f\\<>"'`]/u.test(value)) return;
  // Reject encoded controls/backslashes as well as protocol-relative URLs.
  if (/%(?:0[0-9a-f]|1[0-9a-f]|7f|5c)/i.test(value)) return;
  if (/^https:\/\//i.test(value)) {
    try {
      const url = new URL(value);
      if (
        url.protocol === "https:" &&
        url.hostname &&
        !url.username &&
        !url.password
      )
        return value;
    } catch {
      return;
    }
  }
  if (value.startsWith("//")) return;
  if (/^(?:\/(?!\/)|\.\.?\/|#|\?)/.test(value)) return value;
  if (
    /^[a-z0-9_-][^:]*$/i.test(value) &&
    !value.split(/[/?#]/)[0]?.includes(":")
  )
    return value;
}

function Link({
  url,
  children,
}: {
  url?: string | null | undefined;
  children?: ReactNode;
}) {
  const href = safeUrl(url);
  return href
    ? h("a", { href, rel: "noreferrer noopener" }, children)
    : h("span", null, children);
}

const statuses: Record<PageSpec["status"], string> = {
  synthetic_fixture: "Synthetic fixture — not research evidence",
  preprint: "Preprint — not peer reviewed",
  peer_reviewed: "Peer reviewed (source status)",
  unreviewed: "Unreviewed evidence",
};

export function StatusBanner({ status }: { status: PageSpec["status"] }) {
  return h(
    "aside",
    {
      className: "status-banner",
      role: "note",
      "aria-label": "Research status",
    },
    h("strong", null, "Draft — not reviewed"),
    h(
      "p",
      null,
      Object.hasOwn(statuses, status) ? statuses[status] : statuses.unreviewed,
    ),
  );
}

export function Caption({ text }: { text: string }) {
  return h("figcaption", { className: "caption" }, text);
}

type SectionProps = {
  section: PageSection;
  media?: { caption?: string; url?: string } | undefined;
};
export function AbstractSection({ section }: SectionProps) {
  return h("p", { className: "abstract prose" }, section.text ?? "");
}
export function TextSection({ section }: SectionProps) {
  return h("p", { className: "prose" }, section.text ?? "");
}
function Placeholder({
  section,
  media,
  label,
}: SectionProps & { label: string }) {
  return h(
    "figure",
    null,
    h("p", { className: "placeholder" }, `${label} preview unavailable`),
    media?.url
      ? h("p", null, h(Link, { url: media.url }, `Open ${label.toLowerCase()}`))
      : null,
    h(Caption, {
      text: media?.caption || section.text || `${label} caption unavailable.`,
    }),
  );
}
export function VideoSection(props: SectionProps) {
  return h(Placeholder, { ...props, label: "Video" });
}
export function LabSection(props: SectionProps) {
  return h(Placeholder, { ...props, label: "Lab" });
}
export function FigureSection(props: SectionProps) {
  return h(Placeholder, { ...props, label: "Figure" });
}

/** Spec citations win; context fills gaps. Missing anchors remain visibly unresolved. */
export function resolveCitations(
  spec: PageSpec,
  context: PageContext = {},
): Citation[] {
  const result = new Map<string, Citation>();
  for (const citation of [...spec.citations, ...(context.citations ?? [])]) {
    if (!result.has(citation.id)) result.set(citation.id, citation);
  }
  const sources = new Map(
    (context.sources ?? []).map((source) => [
      source.evidence_id,
      source.anchor,
    ]),
  );
  for (const item of context.evidence?.items ?? []) {
    if (!sources.has(item.id)) sources.set(item.id, item.source);
  }
  for (const section of spec.sections) {
    for (const id of section.evidence_ids ?? []) {
      if (result.has(id)) continue;
      const anchor = sources.get(id);
      let text = `Source reference unavailable for evidence ${id}.`;
      if (anchor && "page" in anchor) {
        text = `Source ${anchor.artifact_hash}, page ${anchor.page}: ${anchor.quote}`;
      } else if (anchor && "dataset_hash" in anchor) {
        text = `Dataset ${anchor.dataset_hash}; columns: ${anchor.columns.join(", ")}`;
      }
      result.set(id, { id, text });
    }
  }
  return [...result.values()];
}

export function CitationList({
  citations,
}: {
  citations: readonly Citation[];
}) {
  return h(
    "section",
    { "aria-labelledby": "page-citations" },
    h("h2", { id: "page-citations" }, "Sources and citations"),
    citations.length
      ? h(
          "ol",
          null,
          ...citations.map((citation, index) =>
            h(
              "li",
              { id: `page-citation-${index + 1}`, key: citation.id },
              h("span", null, `${citation.id}: `),
              h(Link, { url: citation.url }, citation.text),
            ),
          ),
        )
      : h("p", null, "No source references supplied."),
  );
}
export function LicenseBlock({ licenses }: { licenses: readonly License[] }) {
  return h(
    "section",
    { "aria-labelledby": "page-licenses" },
    h("h2", { id: "page-licenses" }, "Licenses and attribution"),
    licenses.length
      ? h(
          "ul",
          null,
          ...licenses.map((license, index) =>
            h(
              "li",
              { key: index },
              h("strong", null, license.name),
              h("p", null, license.attribution),
              h("small", null, `Artifact: ${license.artifact_hash}`),
            ),
          ),
        )
      : h(
          "p",
          null,
          "No licenses supplied. Publication rights have not been established.",
        ),
  );
}

const renderers = {
  abstract: AbstractSection,
  text: TextSection,
  video: VideoSection,
  lab: LabSection,
  figure: FigureSection,
};

/** Shared article tree for Studio preview and static export. Banner is unconditional. */
export function ResearchPage({
  spec,
  context = {},
}: {
  spec: PageSpec;
  context?: PageContext;
}) {
  const citations = resolveCitations(spec, context);
  const numbers = new Map(
    citations.map((citation, index) => [citation.id, index + 1]),
  );
  return h(
    "article",
    { className: "research-page" },
    h(StatusBanner, { status: spec.status }),
    h(
      "header",
      null,
      h("h1", null, spec.title),
      h(
        "ul",
        { className: "authors", "aria-label": "Authors" },
        ...spec.authors.map((author, index) =>
          h(
            "li",
            { key: index },
            author.name,
            author.affiliation ? ` — ${author.affiliation}` : "",
          ),
        ),
      ),
    ),
    ...spec.sections.map((section, index) => {
      const Renderer = renderers[section.kind];
      return h(
        "section",
        {
          key: index,
          "data-kind": section.kind,
          "aria-labelledby": `page-section-${index}`,
        },
        h("h2", { id: `page-section-${index}` }, section.title),
        Renderer
          ? h(Renderer, { section, media: context.media?.[index] })
          : h("p", null, "Unsupported section."),
        (section.evidence_ids?.length ?? 0) > 0
          ? h(
              "nav",
              { "aria-label": `Sources for section ${index + 1}` },
              ...[...new Set(section.evidence_ids)].map((id) =>
                h(
                  "a",
                  { key: id, href: `#page-citation-${numbers.get(id)}` },
                  `[${numbers.get(id)}] `,
                ),
              ),
            )
          : null,
      );
    }),
    h(CitationList, { citations }),
    h(LicenseBlock, { licenses: spec.licenses }),
  );
}

export const PAGE_CSS = `:root{color-scheme:light;font-family:system-ui,sans-serif;color:#19252b;background:#fff}body{margin:0}.research-page{max-width:76ch;margin:auto;padding:clamp(1rem,4vw,3rem);line-height:1.65;overflow-wrap:anywhere}h1,h2{line-height:1.2}section{margin-block:2rem}.status-banner{border:2px solid #8a5100;background:#fff4d6;padding:1rem}.status-banner p{margin-bottom:0}.authors{padding-left:1.2rem}.prose,.caption{white-space:pre-wrap}figure{margin:1rem 0}.placeholder{padding:2rem;border:1px dashed #687780;background:#f5f7f8}.caption,small{color:#455660}a{color:#075ea8;text-underline-offset:.2em}a:focus-visible{outline:3px solid #075ea8;outline-offset:3px}nav a{display:inline-block;margin-right:.4rem}@media print{.research-page{max-width:none}.status-banner{break-inside:avoid}}`;

/** PAGE_CSS rewritten so every rule applies only inside `scope`. The Studio preview
 * cannot use inline styles (CSP `style-src 'self'`), so it ships this as a static,
 * generated stylesheet; `:root` and `body` rules move onto the scope element. */
export function scopedPageCss(scope: string, css: string = PAGE_CSS): string {
  let output = "";
  let index = 0;
  while (index < css.length) {
    const open = css.indexOf("{", index);
    if (open < 0) break;
    const selector = css.slice(index, open).trim();
    let depth = 1;
    let close = open + 1;
    for (; close < css.length && depth; close++) {
      if (css[close] === "{") depth++;
      else if (css[close] === "}") depth--;
    }
    const body = css.slice(open + 1, close - 1);
    if (selector.startsWith("@media"))
      output += `${selector}{${scopedPageCss(scope, body)}}`;
    else {
      const scoped = selector
        .split(",")
        .map((part) => part.trim())
        .map((part) =>
          part === ":root" || part === "body" ? scope : `${scope} ${part}`,
        )
        .join(",");
      output += `${scoped}{${body}}`;
    }
    index = close;
  }
  return output;
}

export const PREVIEW_SCOPE = ".page-preview";
