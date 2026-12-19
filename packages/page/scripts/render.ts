import { readFile, writeFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";
import type { PageSpec } from "../../spec-types/src/generated.ts";
import { renderPage } from "../src/index.ts";
import type { PageContext } from "../src/index.ts";

/** Input must satisfy the existing PageSpec contract; malformed input fails closed. */
export async function renderFile(
  input: string,
  output: string,
  contextPath?: string,
) {
  const spec = JSON.parse(await readFile(input, "utf8")) as PageSpec;
  const context = contextPath
    ? (JSON.parse(await readFile(contextPath, "utf8")) as PageContext)
    : {};
  const html = renderPage(spec, context);
  await writeFile(output, html, { encoding: "utf8", flag: "wx" });
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  const [input, output, contextPath, ...extra] = process.argv.slice(2);
  if (!input || !output || extra.length) {
    console.error("Usage: render.ts PAGE.json OUTPUT.html [CONTEXT.json]");
    process.exitCode = 1;
  } else {
    try {
      await renderFile(input, output, contextPath);
    } catch (error) {
      console.error(
        `Page render failed: ${error instanceof Error ? error.message : String(error)}`,
      );
      process.exitCode = 1;
    }
  }
}
