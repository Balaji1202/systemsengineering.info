1. Each request holds a connection for about 0.19 s, so `50 × 0.19 ≈ 9.5` connections are busy on average. The pool must be bigger than that, with some margin for random bursts: 12 should be stable. With no queue, the latency should be back to the baseline's, about 190 ms at the p50 and a bit over 210 ms at the p99.

2. Change `config.setMaximumPoolSize(8)` to `12`. Three runs, same load as the article:

   ```
   50 req/s | p50 182.6 ms | p99 216.4 ms | max 229.3 ms | errors 0 | distinct bodies 1
   50 req/s | p50 176.3 ms | p99 207.5 ms | max 229.6 ms | errors 0 | distinct bodies 1
   50 req/s | p50 182.5 ms | p99 213.5 ms | max 216.7 ms | errors 0 | distinct bodies 1
   ```

   As predicted: stable, and no better than having no pool at all.

3. Because the cost is per request, not per pool. Twelve connections are enough at 50 requests per second; at 70 you'd need 14, at 500 you'd need 95, and every instance multiplies that against the database's `max_connections` ([Connection pooling](info:connection-pooling)). The pool size has to grow with traffic because each request holds a connection for 101 round trips. Fixing the N+1 cut the hold time to a few milliseconds, so the same 8 connections served 1,600 requests per second. Treat a pool that "needs" to be large as a symptom.
