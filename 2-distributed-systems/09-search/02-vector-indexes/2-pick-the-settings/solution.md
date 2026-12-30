**Unfiltered search.** HNSW with `hnsw.ef_search = 100` measured p95 1.66 ms and recall@10 99.8%. The default of 40 measured 95.7%, below the target, and 200 cost more latency for no extra recall. IVFFlat reached only 79.8% at 20 probes and 5.22 ms p50, so it can't meet the target on this data at this latency.

Set the value where it can't be forgotten: in the search transaction with `SET LOCAL hnsw.ef_search = 100`, or for the application's role with `ALTER ROLE ... SET hnsw.ef_search = 100`.

**Filtered search.** The shared HNSW index with a tenant filter reached only 58.8% to 75.9% recall even with `ef_search` at 400. Two options meet the target:

- Exact search over the tenant's rows, using the B-tree on `tenant_id` and the `+ 0` trick: about 5,000 rows per tenant, 6.7 ms warm in our run, 100% recall. This is the simplest and fits 20 tenants of about 5% each.
- A partial HNSW index per tenant (`WHERE tenant_id = N`): 93.0% recall at `ef_search` = 100 with p50 0.70 ms. Twenty partial indexes are manageable; with list partitioning by tenant, each partition gets its own index automatically.

If tenants grow so exact search per tenant gets too slow, move to partitions with their own HNSW indexes.

**Keep checking.** Save the 200 queries and their exact answers, and run the benchmark in CI against a copy of the data and on a schedule against production-sized data. Alert when recall@10 drops below the target or p95 goes above it, and rerun it whenever someone changes `ef_search`, the index, pgvector's version, or the embedding model. Count results per query too: a filtered search that returns fewer than 10 rows is a bug even if latency looks great.
