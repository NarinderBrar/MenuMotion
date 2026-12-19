import assert from "node:assert/strict";
import test from "node:test";
import { checkModule } from "../src/module-policy.ts";

const VALID = `export default function createLab(api) {
  const geometry = new api.THREE.BoxGeometry(1, 1, 1);
  const material = new api.THREE.MeshStandardMaterial({ color: 0.25 });
  const mesh = new api.THREE.Mesh(geometry, material);
  api.root.appendChild(mesh);
  let angle = 0;
  return {
    controls() {
      return [{ id: "rate", kind: "parameter", label: "Rate" }];
    },
    update(values) {
      const output = api.evaluate(values).y;
      mesh.scale.set(1, output, 1);
      mesh.rotation.y = angle;
      angle += values.rate;
    },
    outputs() {
      return { y: mesh.scale.y };
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}
`;

const BANNED_NAMES = [
  "eval",
  "Function",
  "globalThis",
  "window",
  "self",
  "parent",
  "top",
  "opener",
  "frames",
  "localStorage",
  "sessionStorage",
  "indexedDB",
  "caches",
  "fetch",
  "XMLHttpRequest",
  "WebSocket",
  "EventSource",
  "Worker",
  "SharedWorker",
  "importScripts",
  "navigator",
  "postMessage",
  "location",
  "open",
  "setInterval",
  "constructor",
  "__proto__",
  "prototype",
  "Reflect",
  "Proxy",
  "WebAssembly",
  "ownerDocument",
  "defaultView",
];

const BANNED_MEMBERS = [
  "innerHTML",
  "outerHTML",
  "insertAdjacentHTML",
  "src",
  "href",
  "srcdoc",
  "action",
];

function withStatement(statement: string): string {
  return VALID.replace("  let angle = 0;", `  ${statement}\n  let angle = 0;`);
}

function withPrelude(prelude: string): string {
  return `${prelude}\n${VALID}`;
}

function expectError(source: string, message?: string): void {
  const errors = checkModule(source);
  assert.ok(errors.length > 0, "expected a policy error");
  if (message !== undefined)
    assert.ok(
      errors.some((error) => error.includes(message)),
      `expected ${message}, got ${JSON.stringify(errors)}`,
    );
}

test("a valid generated module passes the policy", () => {
  assert.deepEqual(checkModule(VALID), []);
});

test("exports must be exactly createLab(api)", () => {
  expectError(VALID.replace("createLab", "other"), "exactly one");
  expectError(
    VALID.replace("export default function", "function"),
    "exactly one",
  );
  expectError(withPrelude("export const extra = 1;"), "No exports besides");
});

test("imports and require are rejected", () => {
  expectError(withPrelude('import x from "y";'), "cannot import");
  expectError(withStatement('import("x");'), "cannot import");
  expectError(withStatement('require("x");'), "cannot import");
});

for (const name of BANNED_NAMES) {
  test(`banned identifier ${name} is rejected`, () => {
    expectError(withStatement(`void ${name};`), `Name is not allowed: ${name}`);
  });
}

test("document.cookie is rejected", () => {
  expectError(withStatement("void document.cookie;"), "document.cookie");
});

for (const member of BANNED_MEMBERS) {
  test(`assignment to .${member} is rejected`, () => {
    expectError(
      withStatement(`api.root.${member} = "x";`),
      `assign to ${member}`,
    );
  });
}

test("setAttribute calls are rejected", () => {
  expectError(
    withStatement('api.root.setAttribute("onclick", "x");'),
    "Event-handler attributes are not allowed",
  );
});

test("banned names hidden in template expressions are rejected", () => {
  expectError(withStatement("const note = `value ${fetch}`;"), "fetch");
});

test("string-built window access is rejected", () => {
  expectError(withStatement('window["fe" + "tch"];'), "window");
});

test("ownerDocument and defaultView are rejected", () => {
  const errors = checkModule(
    withStatement("api.root.ownerDocument.defaultView;"),
  );
  assert.ok(errors.includes("Name is not allowed: ownerDocument"));
  assert.ok(errors.includes("Name is not allowed: defaultView"));
});

test("banned names in strings, comments and regex literals are ignored", () => {
  const source = withStatement(
    'const note = "fetch window eval";\n  // fetch window eval\n  /* eval */\n  const pattern = /fetch|window/;',
  );
  assert.deepEqual(checkModule(source), []);
});

test("nested template expressions without banned names are ignored", () => {
  assert.deepEqual(
    checkModule(withStatement("const note = `ok ${1 + 2}`;")),
    [],
  );
});

test("oversized modules are rejected", () => {
  expectError("x".repeat(131073), "size limit");
});

test("errors are deduplicated and capped at twenty", () => {
  const statements = BANNED_NAMES.map((name) => `void ${name};`).join("\n  ");
  const errors = checkModule(withStatement(statements));
  assert.ok(errors.length <= 20);
  assert.equal(new Set(errors).size, errors.length);
});

const inBody = (body: string) =>
  VALID.replace("let angle = 0;", `let angle = 0;\n  ${body}`);

test("a template inside a function body does not hide the code after it", () => {
  assert.ok(
    checkModule(inBody('const s = `${api.x}`; fetch("x"); const t = `a`;'))
      .length > 0,
  );
});

test("unicode escapes outside strings are rejected", () => {
  assert.ok(checkModule(inBody('\\u0066etch("x");')).length > 0);
});

test("a keyword used as a property name is division, not a regex", () => {
  assert.ok(
    checkModule(inBody('const n = api.of / 2; fetch("x") / 1;')).length > 0,
  );
});

test("computed access with banned string keys is rejected", () => {
  assert.ok(checkModule(inBody('api.root["innerHTML"] = "<b>";')).length > 0);
  assert.ok(
    checkModule(inBody('const d = api.root["ownerDocument"];')).length > 0,
  );
});

test("ordinary templates, escapes in strings and regexes still pass", () => {
  const body = [
    "const label = `${values.rate.toFixed(2)} ${api.outputs[0].unit}`;",
    'const text = "line\\nnext \\u00b5m";',
    "const pattern = /^[a-z]+\\d*$/i;",
    "const ratio = angle / 2 / Math.PI;",
    "const items = [1, 2][0];",
  ].join("\n  ");
  assert.deepEqual(checkModule(inBody(body)), []);
});
