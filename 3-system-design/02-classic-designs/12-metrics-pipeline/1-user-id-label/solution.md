**1. Before:** 12 routes × 4 codes × 30 instances × 14 buckets = **20,160 series**. Comfortable.

**After:** every user adds a full set of series on whichever instances and routes they touch. Even if each user hits just 2 routes on 1 instance with 1 status code, that's 2 × 14 = 28 series per user, so 2 million users × 28 ≈ **56 million series in a day**, more than 2,700 times the original. And a histogram makes it worse than a counter would, because every bucket is its own series.

**2. Without protection:** each active series holds an in-memory chunk and an index entry in an ingester, typically a few kilobytes. 56 million series × a few KB is well over a hundred gigabytes of ingester memory for one metric. Ingesters run out of memory and crash, restart, replay their WAL (full of the same series), crash again. Every team's metrics and alerts are affected, not only checkout's. The index grows for good, so queries slow down even after the label is removed, until the data ages out.

**3. Protection, in layers:**

- **At the agent:** a per-metric limit on series (say 10,000 per metric per host) and a deny list of label names (`user_id`, `email`, `request_id`, `session_id`). Drop the label or the samples, and count what was dropped.
- **At the ingesters:** a per-tenant limit on active series (say 2 million for the checkout team). New series beyond the limit are rejected; existing series keep working, so the team's dashboards and alerts don't go dark.
- **Visibility:** a "top metrics by series count" dashboard per team, and an alert to the owning team when a metric's series count jumps.
- **Review:** a lint step in CI that flags label names that look unbounded.

**What the developer should have done:** keep metric labels bounded and put the user id where high-cardinality data belongs:

- In **logs** for each request (`user_id`, `route`, `duration_ms`, `trace_id`), searchable for that one customer.
- In **traces**: the slow request's trace shows exactly where the time went.
- Use the metric's **exemplars**: a slow bucket points to a sample trace id, which leads to the user without a label.
