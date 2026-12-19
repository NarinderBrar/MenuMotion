import { readFileSync } from "node:fs";
import { checkModule } from "../packages/lab-runtime/src/module-policy.ts";

let errors: string[] = [];
try {
  const path = process.argv[2];
  if (path === undefined) errors = ["A module file path is required"];
  else errors = checkModule(readFileSync(path, "utf8"));
} catch (error) {
  errors = [`Cannot read module: ${String(error)}`];
}
process.stdout.write(`${JSON.stringify({ errors })}\n`);
