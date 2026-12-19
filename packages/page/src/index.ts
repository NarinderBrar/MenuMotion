/** Static export entry point: components plus `renderPage` (react-dom/server). */
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { PageSpec } from "../../spec-types/src/generated.ts";
import type { PageContext } from "./components.ts";
import { PAGE_CSS, ResearchPage } from "./components.ts";

export * from "./components.ts";

export function renderPage(spec: PageSpec, context: PageContext = {}): string {
  return (
    "<!doctype html>" +
    renderToStaticMarkup(
      h(
        "html",
        { lang: "en" },
        h(
          "head",
          null,
          h("meta", { charSet: "utf-8" }),
          h("meta", {
            name: "viewport",
            content: "width=device-width, initial-scale=1",
          }),
          h("meta", {
            httpEquiv: "Content-Security-Policy",
            content:
              "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
          }),
          h("title", null, spec.title),
          h("style", null, PAGE_CSS),
        ),
        h("body", null, h("main", null, h(ResearchPage, { spec, context }))),
      ),
    )
  );
}
