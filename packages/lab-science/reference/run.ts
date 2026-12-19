import { runReferences } from "./runner.ts";
const arg = process.argv[2] ?? "ci";
if (!["ci", "long"].includes(arg) || process.argv.length > 3)
  throw new Error("Usage: run.ts [ci|long]");
const report = runReferences(arg as "ci" | "long");
console.log(JSON.stringify(report, null, 2));
process.exitCode = report.passed ? 0 : 1;
