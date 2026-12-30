importance: 4

---

# The tail of a fan-out

A search page queries 40 index shards in parallel and waits for all of them.

1. What fraction of searches wait on at least one shard's p99?
2. The same for p99.9.
3. The team wants fewer than 5% of searches to hit any shard's slow tail. Which shard percentile must they make fast?
