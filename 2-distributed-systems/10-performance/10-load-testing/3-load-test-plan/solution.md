One reasonable plan:

- **Model.** Open loop with random (Poisson) arrivals: orders are requested by independent users. Latency is measured from the intended send time. Tool: k6 with an arrival-rate executor, or Gatling with an open model.
- **Traffic.** Replay a sample of real request parameters from production logs (customer ids, page sizes, filters), so the mix of small and huge accounts and the cache hit rate match production. Authenticated like real clients.
- **Data.** A staging database restored from an anonymized production snapshot, so row counts, index sizes, and the largest accounts are realistic.
- **Steps.** 2 minutes warm-up at 200 req/s (discarded), then 5-minute steps at 200, 400, 600, 800, 1,000, and 1,200 req/s, stopping early if errors exceed 5%. Plus one 60-minute soak at 800 req/s to catch hourly jobs, slow leaks, and garbage-collection effects.
- **Client measurements.** p50, p90, p99, p99.9, max, and error rate per step, per status code.
- **System measurements.** Service CPU and memory, garbage-collection time, request queue length, connection-pool wait time and active connections, database CPU and slow queries, load balancer latency. The load generator's own CPU, to prove it wasn't the bottleneck (two generator machines if needed).
- **Pass criteria.** At 800 req/s: p99 < 250 ms and errors < 0.1% in all of three repeated runs. Also report the knee rate, so we know the headroom above 800.
- **Separately.** A cold-start test (new instance taking traffic) and one failover (database replica promotion) during a 600 req/s run, with the latency spike and its duration recorded.
- **Record.** Commit, configuration, instance types, data snapshot date, and the exact commands, next to the results.
