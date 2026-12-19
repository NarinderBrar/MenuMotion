type Token = {
  readonly kind: "identifier" | "punctuator" | "literal" | "string" | "escape";
  readonly value: string;
};

type ScanState = { depth: number };

const BANNED_NAMES = new Set([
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
]);

const BANNED_MEMBERS = new Set([
  "innerHTML",
  "outerHTML",
  "insertAdjacentHTML",
  "src",
  "href",
  "srcdoc",
  "action",
]);

const MEMBER_ACCESSORS = new Set([".", "?."]);

const REGEX_PREFIXES = new Set([
  "return",
  "typeof",
  "instanceof",
  "in",
  "of",
  "new",
  "delete",
  "void",
  "throw",
  "case",
  "do",
  "else",
  "yield",
  "await",
]);

const PUNCTUATORS = [
  ">>>=",
  "===",
  "!==",
  "**=",
  "&&=",
  "||=",
  "??=",
  "...",
  ">>>",
  "<<=",
  ">>=",
  "=>",
  "==",
  "!=",
  "<=",
  ">=",
  "++",
  "--",
  "+=",
  "-=",
  "*=",
  "/=",
  "%=",
  "&&",
  "||",
  "??",
  "?.",
  "**",
  "<<",
  ">>",
  "&=",
  "|=",
  "^=",
  "{",
  "}",
  "(",
  ")",
  "[",
  "]",
  ".",
  ",",
  ";",
  ":",
  "?",
  "=",
  "+",
  "-",
  "*",
  "/",
  "%",
  "<",
  ">",
  "&",
  "|",
  "^",
  "!",
  "~",
];

const isIdentifierStart = (char: string) => /[A-Za-z_$]/.test(char);
const isIdentifierPart = (char: string) => /[A-Za-z0-9_$]/.test(char);
const isDigit = (char: string | undefined) =>
  char !== undefined && char >= "0" && char <= "9";

function scanString(source: string, start: number): number {
  const quote = source[start]!;
  let index = start + 1;
  while (index < source.length) {
    if (source[index] === "\\") {
      index += 2;
      continue;
    }
    if (source[index] === quote) return index + 1;
    index += 1;
  }
  return index;
}

function scanNumber(source: string, start: number): number {
  let index = start;
  while (index < source.length) {
    const char = source[index]!;
    if (isDigit(char) || char === ".") {
      index += 1;
      continue;
    }
    if (
      (char === "e" || char === "E") &&
      (isDigit(source[index + 1]) ||
        ((source[index + 1] === "+" || source[index + 1] === "-") &&
          isDigit(source[index + 2])))
    ) {
      index += 2;
      continue;
    }
    break;
  }
  return index;
}

function scanRegex(source: string, start: number): number {
  let index = start + 1;
  let inClass = false;
  while (index < source.length) {
    const char = source[index]!;
    if (char === "\\") {
      index += 2;
      continue;
    }
    if (char === "[") {
      inClass = true;
      index += 1;
      continue;
    }
    if (char === "]") {
      inClass = false;
      index += 1;
      continue;
    }
    if (char === "/" && !inClass) {
      index += 1;
      while (index < source.length && /[A-Za-z]/.test(source[index]!))
        index += 1;
      return index;
    }
    if (char === "\n" || char === "\r") return start;
    index += 1;
  }
  return start;
}

function canStartRegex(tokens: readonly Token[]): boolean {
  const previous = tokens.at(-1);
  if (previous === undefined) return true;
  if (previous.kind === "punctuator") {
    return !([")", "]", "}", "++", "--"] as string[]).includes(previous.value);
  }
  if (previous.kind === "identifier") {
    // `obj.of / 2` is division: a keyword used as a property name can't start a regex.
    const before = tokens.at(-2);
    if (before?.kind === "punctuator" && MEMBER_ACCESSORS.has(before.value))
      return false;
    return REGEX_PREFIXES.has(previous.value);
  }
  return false;
}

function scanTemplate(source: string, start: number, tokens: Token[]): number {
  let index = start + 1;
  while (index < source.length) {
    const char = source[index]!;
    if (char === "\\") {
      index += 2;
      continue;
    }
    if (char === "`") return index + 1;
    if (char === "$" && source[index + 1] === "{") {
      // A substitution has its own brace depth: the enclosing code's depth (e.g.
      // inside a function body) must not stop it from ending at its closing brace.
      index = scanCode(source, tokens, { depth: 0 }, index + 2, true);
      if (source[index] === "}") index += 1;
      continue;
    }
    index += 1;
  }
  return index;
}

function scanCode(
  source: string,
  tokens: Token[],
  state: ScanState,
  start: number,
  stopAtBrace = false,
): number {
  let index = start;
  while (index < source.length) {
    const char = source[index]!;
    if (char === "}" && stopAtBrace && state.depth === 0) return index;
    if (/\s/.test(char)) {
      index += 1;
      continue;
    }
    if (char === "/" && source[index + 1] === "/") {
      while (index < source.length && source[index] !== "\n") index += 1;
      continue;
    }
    if (char === "/" && source[index + 1] === "*") {
      index += 2;
      while (
        index < source.length &&
        !(source[index] === "*" && source[index + 1] === "/")
      )
        index += 1;
      index = Math.min(source.length, index + 2);
      continue;
    }
    if (char === "'" || char === '"') {
      const end = scanString(source, index);
      tokens.push({ kind: "string", value: source.slice(index + 1, end - 1) });
      index = end;
      continue;
    }
    if (char === "\\") {
      // Unicode escapes in identifiers (\u0066etch) would hide banned names.
      tokens.push({ kind: "escape", value: char });
      index += 1;
      continue;
    }
    if (char === "`") {
      tokens.push({ kind: "literal", value: "`" });
      index = scanTemplate(source, index, tokens);
      continue;
    }
    if (char === "/" && canStartRegex(tokens)) {
      const end = scanRegex(source, index);
      if (end > index) {
        tokens.push({ kind: "literal", value: "/" });
        index = end;
        continue;
      }
    }
    if (isIdentifierStart(char)) {
      const end = scanIdentifier(source, index);
      tokens.push({ kind: "identifier", value: source.slice(index, end) });
      index = end;
      continue;
    }
    if (isDigit(char) || (char === "." && isDigit(source[index + 1]))) {
      const end = scanNumber(source, index);
      tokens.push({ kind: "literal", value: source.slice(index, end) });
      index = end;
      continue;
    }
    const punctuator = PUNCTUATORS.find((value) =>
      source.startsWith(value, index),
    );
    if (punctuator !== undefined) {
      tokens.push({ kind: "punctuator", value: punctuator });
      if (punctuator === "{") state.depth += 1;
      if (punctuator === "}" && state.depth > 0) state.depth -= 1;
      index += punctuator.length;
      continue;
    }
    index += 1;
  }
  return index;
}

function scanIdentifier(source: string, start: number): number {
  let index = start + 1;
  while (index < source.length && isIdentifierPart(source[index]!)) index += 1;
  return index;
}

function tokenize(source: string): Token[] {
  const tokens: Token[] = [];
  scanCode(source, tokens, { depth: 0 }, 0);
  return tokens;
}

function exportIsValid(tokens: readonly Token[], index: number): boolean {
  const signature = [
    "export",
    "default",
    "function",
    "createLab",
    "(",
    "api",
    ")",
    "{",
  ];
  return signature.every(
    (value, offset) => tokens[index + offset]?.value === value,
  );
}

export function checkModule(source: string): string[] {
  const errors: string[] = [];
  const bytes = new TextEncoder().encode(source).length;
  if (bytes > 131072)
    errors.push("Generated lab module exceeds the size limit");

  const tokens = tokenize(source);
  let validExports = 0;
  for (const [index, token] of tokens.entries()) {
    if (token.kind !== "identifier" || token.value !== "export") continue;
    if (exportIsValid(tokens, index)) validExports += 1;
    else errors.push("No exports besides createLab");
  }
  if (validExports !== 1) {
    errors.push("Define exactly one export default function createLab(api)");
  }

  for (const token of tokens) {
    if (token.kind !== "identifier") continue;
    if (token.value === "import" || token.value === "require") {
      errors.push("Generated lab modules cannot import modules");
    }
    if (BANNED_NAMES.has(token.value)) {
      errors.push(`Name is not allowed: ${token.value}`);
    }
  }

  if (tokens.some((token) => token.kind === "escape")) {
    errors.push("Escape sequences are only allowed inside strings");
  }

  for (const [index, token] of tokens.entries()) {
    if (
      token.kind === "string" &&
      tokens[index - 1]?.value === "[" &&
      tokens[index + 1]?.value === "]" &&
      (BANNED_NAMES.has(token.value) || BANNED_MEMBERS.has(token.value))
    ) {
      errors.push(`Computed access is not allowed: ${token.value}`);
    }
    if (
      token.kind === "identifier" &&
      token.value === "document" &&
      tokens[index + 1]?.value === "." &&
      tokens[index + 2]?.value === "cookie"
    ) {
      errors.push("Name is not allowed: document.cookie");
    }
    if (token.kind !== "punctuator" || !MEMBER_ACCESSORS.has(token.value))
      continue;
    const member = tokens[index + 1];
    if (member?.kind !== "identifier") continue;
    if (BANNED_MEMBERS.has(member.value) && tokens[index + 2]?.value === "=") {
      errors.push(`Generated code cannot assign to ${member.value}`);
    }
    if (member.value === "setAttribute" && tokens[index + 2]?.value === "(") {
      errors.push("Event-handler attributes are not allowed");
    }
  }

  return [...new Set(errors)].slice(0, 20);
}
