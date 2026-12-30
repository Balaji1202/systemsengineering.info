1. **Yes.** A read, idempotent, served by independent replicas. Hedge after about the p95, cancel the loser, and cap hedges at a few percent of traffic.

2. **No**, not as is. Sending a payment twice can charge twice. If the provider supports an idempotency key, a *retry* with the same key after a timeout is safe; a hedge that races two in-flight requests still depends on the provider deduplicating them correctly, and buys little for an operation where correctness matters more than 100 ms.

3. **Yes**, it's the textbook case: a read whose latency on each replica varies independently (garbage collection, a cold segment). Watch the extra load, because vector search is CPU-heavy, so a hedge costs real capacity: keep the cap low.

4. **No.** Both copies would hit the same database, so if it's slow, both are slow, and you've doubled the load on the component that's already struggling. Hedging needs independent sources of slowness.
