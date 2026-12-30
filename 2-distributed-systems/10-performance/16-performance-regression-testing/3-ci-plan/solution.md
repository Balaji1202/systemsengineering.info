One reasonable plan:

**Every pull request, blocking, seconds:**
- `GET /orders` issues **at most 2 queries** for a 50-order page (counting `DataSource` wrapper, against Testcontainers Postgres).
- CSV export allocates **at most 48 KB per 500 orders** after warm-up (allocation guard).
- The orders list response for the standard fixture is **at most 25 KB** and matches a stored hash.
- The price cache: 200 concurrent misses for one key cause **exactly 1** load (the stampede test from [Caching for performance](info:caching-performance)).

These are counts, so they're exact on shared runners and may block merges.

**Pull requests that touch the export or the cache, advisory:**
- JMH for the export and for cache lookups: base branch against the pull request, 8 forks each, interleaved on the same runner. Post the difference and p-value as a comment. Block only if **more than 10% slower with p < 0.01** (a large threshold, because shared runners are noisy); smaller significant changes need a reviewer's acknowledgment.

**Nightly, not blocking:**
- Open-loop load test of `GET /orders` at 300 requests per second for 15 minutes on a dedicated machine against a production-sized database. Budget: **p99 under 120 ms, errors under 0.1%**. Results go into a time series; alert if the p99 exceeds the budget three nights in a row or drifts more than 20% from the 14-day median.

**Production:**
- SLO: 99% of `GET /orders` under 200 ms over 30 days, with burn-rate alerts; dashboards annotated with deploys.

Budgets live in a `PERFORMANCE.md` next to the code (and as constants in the tests), and any change to them needs a reason in the commit.
