import canonicalize from "canonicalize";

export type JsonValue =
  | null
  | boolean
  | number
  | string
  | JsonValue[]
  | { [key: string]: JsonValue };

function validateJson(value: unknown): asserts value is JsonValue {
  if (value === null || typeof value === "boolean") return;
  if (typeof value === "number") {
    if (!Number.isFinite(value) || Math.abs(value) > Number.MAX_SAFE_INTEGER) {
      throw new Error(
        "Numbers must be finite and within the safe integer range",
      );
    }
  } else if (typeof value === "string") {
    for (const character of value) {
      const code = character.codePointAt(0)!;
      if (code >= 0xd800 && code <= 0xdfff)
        throw new Error("Unpaired Unicode surrogate");
    }
  } else if (Array.isArray(value)) {
    for (let index = 0; index < value.length; index++)
      validateJson(value[index]);
  } else if (
    typeof value === "object" &&
    Object.getPrototypeOf(value) === Object.prototype
  ) {
    if (Object.getOwnPropertySymbols(value).length > 0) {
      throw new Error("JSON objects cannot have symbol keys");
    }
    for (const [key, item] of Object.entries(value)) {
      validateJson(key);
      validateJson(item);
    }
  } else {
    throw new Error("Only JSON values can be canonicalized");
  }
}

export function canonicalJson(value: unknown): string {
  validateJson(value);
  return canonicalize(value)!;
}

export async function contentHash(value: unknown): Promise<string> {
  const bytes = new TextEncoder().encode(canonicalJson(value));
  const hash = new Uint8Array(
    await globalThis.crypto.subtle.digest("SHA-256", bytes),
  );
  return `sha256:${Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}

export async function specContentHash(spec: unknown): Promise<string> {
  validateJson(spec);
  if (spec === null || typeof spec !== "object" || Array.isArray(spec)) {
    throw new Error(
      "A spec must be a JSON object with defaults already materialized",
    );
  }
  const { content_hash: _hash, ...content } = spec;
  return contentHash(content);
}
