**Reserve, then settle.** Treat the budget like a hotel credit-card hold:

1. **Before the call**, reserve an estimate: the input tokens (known: count them) plus the request's `max_tokens` (the most the model may write). Atomically subtract it from the tenant's daily bucket with the same Lua script, using `cost = estimate`. If the bucket can't cover it, answer `429` (or a dedicated "budget exhausted" error) before spending anything.
2. **After the call**, settle: the response reports the actual usage. Refund `estimate - actual` to the bucket.
3. If the gateway crashes between the two steps, the reservation is never refunded. Give each reservation an id and a TTL; a sweeper refunds expired, unsettled reservations, or accept the small loss in the tenant's disfavor.

**Worst-case overshoot.** With reservations at `max_tokens`, there's none: the bucket never goes below zero. The cost is pessimism: a tenant near its budget gets rejected even though its calls would usually use far fewer tokens than `max_tokens`. If that's too strict, reserve a typical size (say the tenant's p95 output) instead; the overshoot is then bounded by `(max_tokens - estimate) × concurrent calls`.

**Also limit concurrency.** A call holds resources for up to a minute, so a tenant with 2 million tokens could start 500 calls at once. A per-tenant concurrency limit (in-flight calls, decremented when a call finishes or times out) caps that independently of the token budget.

**Use the hybrid carefully.** Borrowing token batches locally works for requests per second; for a money budget with large, variable costs, call the central store for every reservation. At a few hundred LLM calls per second, that's no load at all, and a 1 ms round trip is nothing next to a 5-second call.

aiengineering.info covers the LLM side: [cost tracking](https://balaji1202.github.io/aiengineering.info/cost.html).
