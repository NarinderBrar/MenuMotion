import { describe, expect, it } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { mkdtemp, readFile, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { PageSpec, ProjectSpec } from "../../spec-types/src/generated.ts";
import {
  ResearchPage,
  renderPage,
  resolveCitations,
  safeUrl,
} from "../src/index.ts";
import { renderFile } from "../scripts/render.ts";

const spec: PageSpec = {
  title: "Research <script>alert(1)</script>",
  authors: [
    { name: 'Author " onmouseover="alert(1)', affiliation: "Institute & Lab" },
  ],
  status: "unreviewed",
  sections: ["abstract", "text", "video", "lab", "figure"].map((kind) => ({
    kind: kind as PageSpec["sections"][number]["kind"],
    title: `${kind} section`,
    text: '<img src=x onerror="alert(1)"> **literal markdown**',
    evidence_ids: ["claim-1", "missing", "claim-1"],
  })),
  citations: [
    { id: "manual", text: "Manual reference", url: "javascript:alert(1)" },
  ],
  licenses: [
    {
      artifact_hash: "a".repeat(64),
      name: "CC BY 4.0",
      attribution: "A & B <script>",
    },
  ],
  public_files: [],
};

describe("static research page", () => {
  it("shares exactly the preview article tree and renders every kind without active media", () => {
    const article = renderToStaticMarkup(createElement(ResearchPage, { spec }));
    const html = renderPage(spec);
    expect(html).toContain(`<main>${article}</main>`);
    for (const kind of ["abstract", "text", "video", "lab", "figure"])
      expect(html).toContain(`data-kind="${kind}"`);
    expect(html.match(/<figcaption/g)).toHaveLength(3);
    expect(html).toContain("Licenses and attribution");
    expect(html).toContain("CC BY 4.0");
    expect(html).toContain("Artifact: " + "a".repeat(64));
    expect(html).toContain("Content-Security-Policy");
    expect(html).toMatch(/^<!doctype html><html lang="en">/);
    expect(html).not.toMatch(/<(script|iframe|img|video|link)\b/i);
    expect(html).not.toMatch(/<[^>]*\s(?:src|onerror|onmouseover)=/);
  });

  it("renders injection payloads as escaped text in all copy fields and captions", () => {
    const html = renderPage(spec, {
      media: {
        2: {
          caption: "</figcaption><script>attack</script>",
          url: 'https://example.org/" onclick="bad',
        },
      },
    });
    expect(html).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
    expect(html).toContain(
      "&lt;/figcaption&gt;&lt;script&gt;attack&lt;/script&gt;",
    );
    expect(html).toContain("**literal markdown**");
    expect(html).toContain("Institute &amp; Lab");
    expect(html).not.toContain("javascript:");
    expect(html).not.toContain('href="https://example.org/');
  });

  it.each([
    "unreviewed",
    "preprint",
    "peer_reviewed",
    "synthetic_fixture",
  ] as const)("always includes draft and evidence status for %s", (status) => {
    const html = renderPage({
      ...spec,
      status,
      sections: [],
      banner: false,
    } as PageSpec);
    expect(html).toContain('aria-label="Research status"');
    expect(html).toContain("Draft — not reviewed");
    expect(html).toContain(
      {
        unreviewed: "Unreviewed evidence",
        preprint: "Preprint — not peer reviewed",
        peer_reviewed: "Peer reviewed (source status)",
        synthetic_fixture: "Synthetic fixture — not research evidence",
      }[status],
    );
  });

  it("resolves anchors with stable deduplicated citation links and visible missing evidence", () => {
    const context = {
      sources: [
        {
          evidence_id: "claim-1",
          anchor: {
            artifact_hash: "b".repeat(64),
            page: 7,
            quote: "Source <quote>",
          },
        },
      ],
    };
    const citations = resolveCitations(spec, context);
    expect(citations.map((c) => c.id)).toEqual([
      "manual",
      "claim-1",
      "missing",
    ]);
    expect(citations[1]?.text).toContain("page 7: Source <quote>");
    expect(citations[2]?.text).toContain("unavailable");
    const html = renderPage(spec, context);
    expect(html).toContain('href="#page-citation-2"');
    expect(html).toContain('id="page-citation-2"');
    expect(html).toContain("Source &lt;quote&gt;");
    expect(
      resolveCitations(spec, {
        ...context,
        citations: [{ id: "manual", text: "Replacement" }],
      })[0]?.text,
    ).toBe("Manual reference");
  });

  it("uses the existing full project fixture evidence without changing contracts", async () => {
    const project = JSON.parse(
      await readFile(
        new URL("../../spec-types/fixtures/project-v1.json", import.meta.url),
        "utf8",
      ),
    ) as ProjectSpec;
    const ids = project.evidence.items.map((item) => item.id);
    const page = {
      ...project.page,
      sections: [
        { kind: "text" as const, title: "Evidence", evidence_ids: ids },
      ],
    };
    const citations = resolveCitations(page, { evidence: project.evidence });
    for (const id of ids) expect(citations.some((c) => c.id === id)).toBe(true);
    expect(citations.some((c) => c.text.includes("Dataset "))).toBe(true);
    expect(renderPage(page, { evidence: project.evidence })).toContain(
      "Draft — not reviewed",
    );
  });

  it("shows empty metadata explicitly and renders safe context links and captions", () => {
    const html = renderPage(
      {
        ...spec,
        licenses: [],
        citations: [],
        sections: [{ kind: "video", title: "Video" }],
      },
      {
        media: {
          0: {
            caption: "Caption & transcript",
            url: "https://example.org/video",
          },
        },
      },
    );
    expect(html).toContain("No source references supplied.");
    expect(html).toContain("Publication rights have not been established.");
    expect(html).toContain('href="https://example.org/video"');
    expect(html).toContain("Caption &amp; transcript");
  });

  it("writes a complete offline HTML document and refuses to overwrite output", async () => {
    const dir = await mkdtemp(join(tmpdir(), "menumotion-page-"));
    try {
      const input = join(dir, "page.json");
      const output = join(dir, "index.html");
      const context = join(dir, "context.json");
      await writeFile(input, JSON.stringify(spec));
      await writeFile(
        context,
        JSON.stringify({ media: { 2: { caption: "CLI caption" } } }),
      );
      await renderFile(input, output, context);
      expect(await readFile(output, "utf8")).toContain("CLI caption");
      await expect(renderFile(input, output)).rejects.toThrow();
      await writeFile(input, "invalid json");
      await expect(renderFile(input, join(dir, "bad.html"))).rejects.toThrow();
    } finally {
      await rm(dir, { recursive: true, force: true });
    }
  });
});

describe("URL allowlist", () => {
  it.each([
    "javascript:alert(1)",
    "data:text/html,test",
    "http://example.org",
    "//evil.org",
    "\\evil.org",
    "https://user:pass@example.org",
    'https://example.org/" onerror="x',
    "java\nscript:x",
    "/%5cevil",
    "/%0ax",
    "mailto:test@example.org",
    "https://",
    "file:///tmp/x",
  ])("rejects %s", (url) => expect(safeUrl(url)).toBeUndefined());
  it.each([
    "https://example.org/a?b=c&d=e",
    "/files/a.pdf",
    "./a.pdf",
    "../a.pdf",
    "captions.vtt",
    "#source",
    "?page=2",
  ])("allows %s", (url) => expect(safeUrl(url)).toBe(url));
});

describe("scoped preview stylesheet", () => {
  it("scopes every rule, including root, body and media rules", async () => {
    const { scopedPageCss } = await import("../src/index.ts");
    expect(
      scopedPageCss(
        ".s",
        ":root{color:red}body{margin:0}h1,h2{line-height:1}@media print{a{color:blue}}",
      ),
    ).toBe(
      ".s{color:red}.s{margin:0}.s h1,.s h2{line-height:1}@media print{.s a{color:blue}}",
    );
  });

  it("matches the generated Studio stylesheet", async () => {
    const { PREVIEW_CSS_PATH, previewCss } = await import(
      "../scripts/preview-css.ts"
    );
    expect(await readFile(PREVIEW_CSS_PATH, "utf8")).toBe(previewCss());
  });
});
