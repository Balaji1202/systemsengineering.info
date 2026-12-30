The probability that none of n independent sub-queries is slow is 0.99ⁿ, so at least one is slow with probability 1 − 0.99ⁿ.

1. 8 shards × 2 sub-queries = 16: 1 − 0.99¹⁶ ≈ **15%**. A per-shard p99 has become roughly the query's p85.
2. 32 shards × 2 = 64: 1 − 0.99⁶⁴ ≈ **47%**. Almost half of all queries now see a slow sub-query. More shards make every query more exposed to the tail ([tail latency](info:tail-latency)).
3. A sub-query is now slow only if the original *and* the hedge are both slow: about 0.01 × 0.01 = 0.0001. Over 16 sub-queries, 1 − 0.9999¹⁶ ≈ **0.16%** of queries. (A hedged sub-query still waits at least until the p95 time before its hedge starts, so it isn't as fast as a normal one, but it avoids the long tail.)

   The cost: about 5% of sub-queries are sent twice (those that passed their p95 time), so 5% more shard load. Hedging works only when slowness is mostly random (a GC pause, a busy neighbor). If a shard is slow because it's overloaded, hedges add load to its replica too, so cap hedges at a small percentage of traffic.
