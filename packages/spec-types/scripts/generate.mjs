import { readFile, writeFile } from "node:fs/promises";
import { compileFromFile } from "json-schema-to-typescript";

const schemaPath = new URL("../schema/catalog.json", import.meta.url);
const outputPath = new URL("../src/generated.ts", import.meta.url);
const output = await compileFromFile(schemaPath.pathname, {
  bannerComment:
    "/* Generated from Pydantic. Run make contracts; do not edit. */",
  additionalProperties: false,
  format: true,
});
if (process.argv.includes("--check")) {
  const existing = await readFile(outputPath, "utf8").catch(() => "");
  if (existing !== output) {
    throw new Error("TypeScript contract drift: run make contracts");
  }
} else {
  await writeFile(outputPath, output);
}
