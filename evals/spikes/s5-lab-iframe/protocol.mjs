export const LAB_ORIGIN = "http://127.0.0.1:4180";
export const HOST_ORIGIN = "http://127.0.0.1:4181";
export const CHECKS = [
  "parent DOM isolated",
  "bundled stylesheet loaded",
  "built worker computes",
  "inline script blocked",
  "eval blocked",
  "blob worker blocked",
  "cross-origin fetch blocked",
];

export function validRun(data) {
  return (
    data !== null &&
    typeof data === "object" &&
    Object.keys(data).length === 1 &&
    data.type === "run"
  );
}

export function validReport(data) {
  return (
    data !== null &&
    typeof data === "object" &&
    Object.keys(data).length === 2 &&
    data.type === "report" &&
    Array.isArray(data.checks) &&
    data.checks.length === CHECKS.length &&
    CHECKS.every(
      (name) =>
        data.checks.filter(
          (check) =>
            check !== null &&
            typeof check === "object" &&
            Object.keys(check).length === 3 &&
            check.name === name &&
            typeof check.pass === "boolean" &&
            typeof check.detail === "string" &&
            check.detail.length <= 2048,
        ).length === 1,
    )
  );
}

export function messageProblem(event, origin, source, validate) {
  if (event.origin !== origin) return "origin";
  if (event.source !== source) return "source";
  if (!validate(event.data)) return "schema";
  return null;
}
