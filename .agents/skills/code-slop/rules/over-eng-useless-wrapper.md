---
title: Useless Wrapper Functions
impact: HIGH
impactDescription: "Adds indirection layer for no behavioural gain; callers chase one extra hop to find real code"
tags: over-engineering, wrappers, indirection, ai-fingerprint
---

## Useless Wrapper Functions

**Impact: HIGH (Adds indirection layer for no behavioural gain; callers chase one extra hop to find real code)**

A function that exists only to delegate to another function, with no added validation, transformation, or context. AI generates these because it pattern-matches on "wrap external dependencies for testability" but applies it indiscriminately.

A wrapper earns its place when it adds **something** the underlying call doesn't: validation, default arguments, error normalisation, logging, retry logic, type narrowing. A wrapper that just forwards arguments is pure indirection.

## Incorrect

```typescript
// ❌ Wrapper that only forwards calls
class StripeWrapper {
  private stripe: Stripe;
  constructor(stripe: Stripe) { this.stripe = stripe; }

  charge(amount: number, token: string) {
    return this.stripe.charges.create({ amount, source: token });
  }

  refund(chargeId: string) {
    return this.stripe.refunds.create({ charge: chargeId });
  }
}
```

**Why it's slop:**
- `UserService::findUser($id)` does exactly what `$repo->find($id)` does
- Every caller now goes through TWO layers (`Service → Repo`) to find the actual logic
- Adding a parameter requires touching both files
- Tests of `UserService` mostly verify "did we call the repo correctly?" — they don't verify business behaviour

## Correct

```typescript
// ✅ Drop the wrapper; use the underlying client directly
export async function chargeOrder(stripe: Stripe, order: Order, token: string) {
  return stripe.charges.create({ amount: order.totalCents, source: token });
}
```

## When a wrapper IS worth keeping

A wrapper earns its place when it adds something real:

```typescript
// ✅ Wrapper that normalises errors + adds retry — real value
export class ResilientStripeGateway {
  constructor(private readonly stripe: Stripe) {}

  charge(amount: Money, token: string): Promise<Stripe.Charge> {
    return retry({ times: 3, delayMs: 200 }, async () => {
      try {
        return await this.stripe.charges.create({
          amount: amount.cents,
          currency: amount.currency,
          source: token,
        });
      } catch (error) {
        if (error instanceof Stripe.errors.StripeCardError) {
          throw new PaymentDeclinedError(error.message, { cause: error }); // domain error
        }
        throw error;
      }
    });
  }
}
```

This wrapper adds:
- Retry on transient failures
- Domain-specific exception (`PaymentDeclined`, not `CardException`)
- Type-safe `Money` input rather than raw cents + currency strings

That's worth the file.

**Why it reads human:**
- Wrappers exist when they add value; non-wrappers don't pad the layer count
- Caller can see "this charge call is resilient" because the type is `ResilientStripeGateway`
- No mystery hops to chase

## Detection

```bash
# Heuristic: methods that are one-liners and just call $this->dependency->method($args)
# TS — same heuristic
grep -rEn -A1 '^\s+(public |async )?[a-zA-Z]+\([^)]*\):' --include='*.ts' src/ | \
  awk '/[a-zA-Z]+\(/{name=$0; next} /return this\.[a-zA-Z]+\./{print name; print $0; print "---"}'
```

The cleanest signal: **call-sites**. If a wrapper is called from exactly one place, it's almost certainly slop. Inline it.

```bash
# For each exported function, count call sites
# (rough — use the editor's "Find All References" for accurate results)
```

Reference: [Sandi Metz — The Wrong Abstraction](https://sandimetz.com/blog/2016/1/20/the-wrong-abstraction) · [Martin Fowler — Inline Function](https://refactoring.com/catalog/inlineFunction.html) · Internal: [`over-eng-single-method-class`](over-eng-single-method-class.md), [`over-eng-premature-interface`](over-eng-premature-interface.md)
