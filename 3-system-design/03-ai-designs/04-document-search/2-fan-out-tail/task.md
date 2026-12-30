importance: 3

---

# The fan-out tail

Each query sends a keyword and a vector sub-query to every shard and waits for all of them. Assume each sub-query is "slow" (above its p99) 1% of the time, independently.

1. With 8 shards, what fraction of queries wait for at least one slow sub-query?
2. The corpus grows and you go to 32 shards. What now?
3. You add hedging: if a sub-query hasn't answered by its p95 time, the query service sends it again to the replica and uses the first answer. Roughly what fraction of queries is now slow, and what does hedging cost?
