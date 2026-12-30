**What changes.**

- Each payment records **which provider** it was sent to (`provider` column), and the provider-side reference. Webhooks, reconciliation and refunds are per provider: a refund must go to the provider that captured the charge.
- Customers' saved payment methods are tokens, and tokens are provider-specific. A card saved with provider A can't be charged through provider B without the customer re-entering it or a network token that both support. Failover often only works for new card entries.
- The ledger gets a receivable account per provider, and reconciliation runs once per provider's settlement file.
- A routing component decides the provider per payment, with a circuit breaker per provider ([Reliability patterns](info:reliability-patterns)).

**The new failure: charging through both.** Provider A times out. The router concludes A is down and sends the same payment to B. B succeeds. Later, A's charge turns out to have gone through. The customer paid twice, and provider-side idempotency can't help, because the two providers don't know about each other.

**Prevention:**

- **Never fail over a payment whose outcome at A is unknown.** Only a definite failure (connection refused before sending, an explicit error code that means "not processed") allows trying B. A timeout puts the payment in `pending_confirmation` with A, exactly as before.
- Fail over **new payments**, not in-flight ones: when A's circuit breaker opens, route new payment attempts to B; in-flight unknowns wait for A's webhook or reconciliation.
- Record each attempt as a row (`payment_attempts(payment_id, provider, reference, status)`) with a constraint that at most one attempt per payment can be `captured`, and a reconciliation check that refunds any second capture automatically.

The honest summary for management: a second provider is a large project with permanent costs (two integrations, two reconciliations, token portability) and it reduces, but doesn't remove, outage impact for saved cards. It may still be worth it; it's not a switch.
