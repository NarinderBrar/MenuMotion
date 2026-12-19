export class ExpressionError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ExpressionError";
  }
}

export type Node =
  | { readonly kind: "number"; readonly value: number }
  | { readonly kind: "symbol"; readonly name: string }
  | { readonly kind: "unary"; readonly operand: Node }
  | {
      readonly kind: "binary";
      readonly op: "+" | "-" | "*" | "/" | "^";
      readonly left: Node;
      readonly right: Node;
    }
  | {
      readonly kind: "call";
      readonly name: string;
      readonly args: readonly Node[];
    };

type TokenKind =
  | "number"
  | "ident"
  | "plus"
  | "minus"
  | "star"
  | "slash"
  | "caret"
  | "lparen"
  | "rparen"
  | "comma";

type Token = { readonly kind: TokenKind; readonly text: string };

type BinaryOp = "+" | "-" | "*" | "/" | "^";

const MAX_SOURCE_LENGTH = 2000;
const MAX_NODES = 256;
const MAX_DEPTH = 64;

const FUNCTION_ARITY: Readonly<Record<string, number>> = {
  sqrt: 1,
  exp: 1,
  log: 1,
  log10: 1,
  sin: 1,
  cos: 1,
  tan: 1,
  abs: 1,
  min: 2,
  max: 2,
  pow: 2,
};

const TOKEN_PATTERN =
  /[ \t\r\n]*(?:([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)|([A-Za-z_][A-Za-z0-9_]{0,63})|(\+)|(-)|(\*)|(\/)|(\^)|(\()|(\))|(,))/y;

const SPACE_ONLY = /^[ \t\r\n]*$/;

const TOKEN_GROUPS: readonly TokenKind[] = [
  "number",
  "ident",
  "plus",
  "minus",
  "star",
  "slash",
  "caret",
  "lparen",
  "rparen",
  "comma",
];

function tokenize(source: string): Token[] {
  const tokens: Token[] = [];
  let position = 0;
  while (position < source.length) {
    if (SPACE_ONLY.test(source.slice(position))) break;
    TOKEN_PATTERN.lastIndex = position;
    const match = TOKEN_PATTERN.exec(source);
    if (!match) throw new ExpressionError("Invalid expression");
    const index = TOKEN_GROUPS.findIndex(
      (_, group) => match[group + 1] !== undefined,
    );
    if (index < 0) throw new ExpressionError("Invalid expression");
    tokens.push({ kind: TOKEN_GROUPS[index]!, text: match[index + 1]! });
    position = TOKEN_PATTERN.lastIndex;
  }
  return tokens;
}

class Parser {
  private position = 0;
  private nesting = 0;
  private readonly tokens: readonly Token[];
  private readonly symbols: ReadonlySet<string>;

  constructor(tokens: readonly Token[], symbols: ReadonlySet<string>) {
    this.tokens = tokens;
    this.symbols = symbols;
  }

  private enter(): void {
    this.nesting += 1;
    if (this.nesting > MAX_DEPTH) {
      throw new ExpressionError("Expression too large");
    }
  }

  parse(): Node {
    if (this.tokens.length === 0)
      throw new ExpressionError("Invalid expression");
    const node = this.expression();
    if (this.position !== this.tokens.length) {
      throw new ExpressionError("Invalid expression");
    }
    return node;
  }

  private peek(): Token | undefined {
    return this.tokens[this.position];
  }

  private accept(kind: TokenKind): boolean {
    const token = this.peek();
    if (token?.kind !== kind) return false;
    this.position += 1;
    return true;
  }

  private expect(kind: TokenKind): void {
    if (!this.accept(kind)) throw new ExpressionError("Invalid expression");
  }

  private expression(): Node {
    let node = this.term();
    let token = this.peek();
    while (token?.kind === "plus" || token?.kind === "minus") {
      const op: BinaryOp = token.kind === "plus" ? "+" : "-";
      this.position += 1;
      node = { kind: "binary", op, left: node, right: this.term() };
      token = this.peek();
    }
    return node;
  }

  private term(): Node {
    let node = this.unary();
    let token = this.peek();
    while (token?.kind === "star" || token?.kind === "slash") {
      const op: BinaryOp = token.kind === "star" ? "*" : "/";
      this.position += 1;
      node = { kind: "binary", op, left: node, right: this.unary() };
      token = this.peek();
    }
    return node;
  }

  private unary(): Node {
    if (!this.accept("minus")) return this.power();
    this.enter();
    const operand = this.unary();
    this.nesting -= 1;
    return { kind: "unary", operand };
  }

  private power(): Node {
    const node = this.atom();
    if (!this.accept("caret")) return node;
    this.enter();
    const exponent = this.unary();
    this.nesting -= 1;
    return { kind: "binary", op: "^", left: node, right: exponent };
  }

  private atom(): Node {
    const token = this.peek();
    if (!token) throw new ExpressionError("Invalid expression");
    if (token.kind === "number") {
      this.position += 1;
      return { kind: "number", value: Number(token.text) };
    }
    if (token.kind === "lparen") {
      this.position += 1;
      this.enter();
      const node = this.expression();
      this.nesting -= 1;
      this.expect("rparen");
      return node;
    }
    if (token.kind !== "ident") throw new ExpressionError("Invalid expression");
    this.position += 1;
    const name = token.text;
    if (this.accept("lparen")) {
      this.enter();
      const args: Node[] = [];
      const following = this.peek();
      if (!following || following.kind !== "rparen") {
        while (true) {
          args.push(this.expression());
          if (!this.accept("comma")) break;
        }
      }
      this.nesting -= 1;
      this.expect("rparen");
      // Own keys only: "constructor" or "toString" must not resolve via the prototype.
      const arity = Object.hasOwn(FUNCTION_ARITY, name)
        ? FUNCTION_ARITY[name]
        : undefined;
      if (arity === undefined)
        throw new ExpressionError(`Unknown function: ${name}`);
      if (args.length !== arity) {
        throw new ExpressionError(`Wrong argument count: ${name}`);
      }
      return { kind: "call", name, args };
    }
    if (name === "pi") return { kind: "number", value: Math.PI };
    if (name === "e") return { kind: "number", value: Math.E };
    if (!this.symbols.has(name))
      throw new ExpressionError(`Unknown symbol: ${name}`);
    return { kind: "symbol", name };
  }
}

function children(node: Node): readonly Node[] {
  if (node.kind === "unary") return [node.operand];
  if (node.kind === "binary") return [node.left, node.right];
  if (node.kind === "call") return node.args;
  return [];
}

function size(node: Node): number {
  return 1 + children(node).reduce((total, child) => total + size(child), 0);
}

function depth(node: Node): number {
  return 1 + Math.max(0, ...children(node).map(depth));
}

export function parse(source: string, symbols: ReadonlySet<string>): Node {
  if (source.length > MAX_SOURCE_LENGTH) {
    throw new ExpressionError("Expression too large");
  }
  const node = new Parser(tokenize(source), symbols).parse();
  if (size(node) > MAX_NODES || depth(node) > MAX_DEPTH) {
    throw new ExpressionError("Expression too large");
  }
  return node;
}

function finite(value: number): number {
  if (!Number.isFinite(value)) throw new ExpressionError("Non-finite result");
  return value;
}

function applyFunction(name: string, args: readonly number[]): number {
  switch (name) {
    case "sqrt":
      return Math.sqrt(args[0]!);
    case "exp":
      return Math.exp(args[0]!);
    case "log":
      return Math.log(args[0]!);
    case "log10":
      return Math.log10(args[0]!);
    case "sin":
      return Math.sin(args[0]!);
    case "cos":
      return Math.cos(args[0]!);
    case "tan":
      return Math.tan(args[0]!);
    case "abs":
      return Math.abs(args[0]!);
    case "min":
      return Math.min(args[0]!, args[1]!);
    case "max":
      return Math.max(args[0]!, args[1]!);
    default:
      return Math.pow(args[0]!, args[1]!);
  }
}

export function evaluate(
  node: Node,
  values: Readonly<Record<string, number>>,
): number {
  if (node.kind === "number") return finite(node.value);
  if (node.kind === "symbol") {
    const value = Object.hasOwn(values, node.name)
      ? values[node.name]
      : undefined;
    if (value === undefined)
      throw new ExpressionError(`Unknown symbol: ${node.name}`);
    return finite(value);
  }
  if (node.kind === "unary") return finite(-evaluate(node.operand, values));
  if (node.kind === "binary") {
    const left = evaluate(node.left, values);
    const right = evaluate(node.right, values);
    switch (node.op) {
      case "+":
        return finite(left + right);
      case "-":
        return finite(left - right);
      case "*":
        return finite(left * right);
      case "/":
        return finite(left / right);
      default:
        return finite(Math.pow(left, right));
    }
  }
  return finite(
    applyFunction(
      node.name,
      node.args.map((arg) => evaluate(arg, values)),
    ),
  );
}

export function freeSymbols(node: Node): ReadonlySet<string> {
  if (node.kind === "symbol") return new Set([node.name]);
  const symbols = new Set<string>();
  for (const child of children(node)) {
    for (const name of freeSymbols(child)) symbols.add(name);
  }
  return symbols;
}
