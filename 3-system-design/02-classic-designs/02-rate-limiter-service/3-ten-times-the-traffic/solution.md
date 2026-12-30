**State barely grows:** 15 million keys × ~100 bytes is 1.5 GB. Memory isn't the problem.

**The central call rate is.** With batches of 10 tokens, the store sees about 1 million borrow calls per second: ten Redis shards at ~100,000 operations per second each, before replicas and headroom. Options, cheapest first:

- **Bigger batches for hot keys.** Most traffic comes from a small share of keys. Let the batch size adapt per key: 10 for an average key, 100 or 1,000 for a key doing 50,000 requests per second. The store's load falls by roughly the same factor for those keys. The overshoot bound grows with the batch, so keep borrowed tokens short-lived (under a second).
- **More shards.** Redis shards scale horizontally by key hash; going from 2 to 20 shards is operational work, not redesign.
- **Local-only limits for low-value rules.** A per-gateway limiter for "protect the catalog from floods" is good enough and costs no network calls at all; keep central coordination for rules where accuracy matters.

**Check the gateway too.** At 10M requests per second, the gateways themselves are hundreds of instances, which makes the local `limit / N` fallback much less accurate (each instance gets 1/500 of a limit). Consider fallback limits per instance that are deliberately generous, plus alerting, rather than precise.
