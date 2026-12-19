---
title: Null Checks for Impossible Nulls
impact: HIGH
impactDescription: "Defensive code in places that can't fail; clutters the path and signals model didn't trust the type system"
tags: defensive-programming, null-checks, type-safety, ai-fingerprint
---

## Null Checks for Impossible Nulls

**Impact: HIGH (Defensive code in places that can't fail; clutters the path and signals model didn't trust the type system)**

When the type system or surrounding code already guarantees a value is non-null, a defensive null check adds noise and tells the reader "the author wasn't sure". Common cases:

- A non-nullable parameter (typed `User $user`, not `?User $user`) — can't be null
- After `Model::findOrFail()` — never returns null (throws on miss)
- After a non-null assertion in the previous line
- Inside a `forEach` / `map` loop where the iterable can't contain null

The pattern signals the model defaulted to "check everything for safety" without reading the types around it.

## Incorrect

```typescript
// ❌ TS: defensive checks the compiler already enforced

function greet(user: User): string {       // `user: User` — non-null in type system
  if (!user) return '';                    // dead branch; TS would error
  return `Hi, ${user.name}`;
}

// ❌ Defensive after a guard
function process(user: User | null): void {
  if (!user) return;                       // narrows to User
  if (user) {                              // always true after the guard
    doStuff(user);
  }
}

// ❌ Optional chaining on a definitely-defined value
const userId = currentUser.id;             // currentUser is non-nullable here
console.log(currentUser?.email);           // ?. is unnecessary
```

**Why it's slop:**
- The dead branch is dead — never executes; reviewers must mentally rule it out
- Signals the author didn't trust the type system
- Stacking redundant guards in one function (the third example) is unmistakable

## Correct

```typescript
// ✅ Trust the types
function greet(user: User): string {
  return `Hi, ${user.name}`;
}

// ✅ Single guard; TS narrows the type below
function process(user: User | null): void {
  if (!user) return;
  doStuff(user);   // TS knows user is User here
}

// ✅ No optional chaining when not optional
console.log(currentUser.email);
```

**Why it reads human:**
- Each line carries weight; no dead branches
- Type system does the work, not runtime checks
- Reader can scan past the function without ruling out impossible paths

## When null checks ARE warranted

- **At trust boundaries** — input from HTTP/queue/file, before the type narrows
- **On nullable returns** from third-party libraries (e.g., `Array.prototype.find()` returns `T | undefined`)
- **In `try {} catch` flows** where the value might be partially constructed
- **When the type really IS nullable** — `?User $user` parameters that the caller can leave empty

The test: **does the type say it could be null?** If yes, check. If no, trust.

## Detection

```bash
# TS: optional chaining on values typed as non-null
# (best caught via TS strict mode: noUncheckedIndexedAccess + strictNullChecks)
npx tsc --noEmit --strict
```

**TypeScript strict mode is your best mechanical defense** — it will flag "condition is always false" or "value is never null". Adopt them and most of these impossible-null checks disappear from new code automatically.

Reference: [TS strict mode](https://www.typescriptlang.org/tsconfig#strict) · Internal: [`defensive-generic-catch`](defensive-generic-catch.md), [`defensive-missing-real`](defensive-missing-real.md)
