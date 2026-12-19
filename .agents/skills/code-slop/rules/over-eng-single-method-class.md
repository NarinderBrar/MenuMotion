---
title: Single-Method Class That Should Be a Function
impact: HIGH
impactDescription: "Wraps a free function in class ceremony for no reason"
tags: over-engineering, classes, ai-fingerprint
---

## Single-Method Class That Should Be a Function

**Impact: HIGH (Wraps a free function in class ceremony for no reason)**

A class with exactly one public method, no state, and no dependencies should usually be a function. AI generates these because its training data is enterprise Java/C# where classes are mandatory for everything. TypeScript supports free functions and modules — the wrapping ceremony is pure slop.

The exception: a class is legitimate when it has constructor-injected dependencies and represents a named domain action. The slop variant is the class with no constructor, no state, one static method, and no clear domain identity.

## Incorrect

```typescript
// ❌ Class wrapping a single pure function
class StringUtil {
  static capitalize(s: string): string {
    return s.charAt(0).toUpperCase() + s.slice(1);
  }
}

class ResponseFormatter {
  static format(data: unknown): ApiResponse {
    return { data, timestamp: Date.now() };
  }
}
```

**Why it's slop:**
- Callers write `StringFormatter::slugify(...)` instead of `slugify(...)`
- `new EmailValidator()->isValid($email)` is six tokens for what should be one
- The class adds no encapsulation (no state to encapsulate)
- Importing/autoloading the class wastes bytes for zero benefit
- Pattern is recognisably "Java port" — TS has first-class functions

## Correct

```typescript
// ✅ Free exported functions
export function capitalize(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function formatResponse<T>(data: T): ApiResponse<T> {
  return { data, timestamp: Date.now() };
}
```

**Why it reads human:**
- Caller writes `slugify(input)` — one token, no ceremony
- No autoloader hit, no class instantiation, no dependency to mock in tests
- Functions are testable directly with no setup

## Single-method class is OK when…

These are legitimate, NOT slop:

```typescript
// ✅ Named domain action with injected dependencies
export class PlaceOrder {
  constructor(
    private readonly payments: PaymentGateway,
    private readonly inventory: InventoryService,
  ) {}

  async execute(request: OrderRequest): Promise<Order> { /* ... */ }
}

// ✅ Framework-required shape (e.g., a class the library instantiates or extends)
export class AppErrorBoundary extends Component<Props, State> { /* ... */ }
```

The test: **does it have state, dependencies, or a domain identity beyond "I wrap a function"?** If yes, it's a class. If no, it should be a function.

## Detection

```bash
# TS — classes with one method and no constructor or fields
grep -rln 'class\s\+[A-Z]' --include='*.ts' src/ | while read f; do
  METHODS=$(grep -cE '^\s+(public\s+|private\s+|protected\s+)?[a-zA-Z]+\s*\(' "$f")
  CTOR=$(grep -c 'constructor' "$f")
  if [ "$METHODS" = "1" ] && [ "$CTOR" = "0" ]; then
    echo "SUSPECT: $f"
  fi
done
```

Reference: Internal: [`naming-suffix-abuse`](naming-suffix-abuse.md), [`over-eng-useless-wrapper`](over-eng-useless-wrapper.md)
