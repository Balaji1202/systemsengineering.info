The index is never used. Its operator class, `vector_l2_ops`, supports the Euclidean distance operator `<->`; the query sorts by cosine distance, `<=>`. The planner can only use an index whose operator class matches the `ORDER BY` operator, so it scans every row and sorts:

```
 Limit (actual time=1.158..1.158 rows=10.00 loops=1)
   ->  Sort (actual time=1.157..1.157 rows=10.00 loops=1)
         Sort Key: ((docs.embedding <=> (InitPlan 1).col1))
         Sort Method: top-N heapsort  Memory: 25kB
         ->  Seq Scan on docs (actual time=0.033..1.013 rows=5030.00 loops=1)
 Execution Time: 1.172 ms
```

At 5,000 rows that takes about a millisecond, so nobody notices. At a few million it will take seconds, and the index will still be sitting there unused, costing disk and write time.

With the matching operator, the same index is used:

```sql
EXPLAIN ANALYZE SELECT id FROM docs ORDER BY embedding <-> (SELECT embedding FROM queries WHERE id = 1) LIMIT 10;
```

```
 Limit (actual time=0.510..0.514 rows=10.00 loops=1)
   ->  Index Scan using docs_embedding_idx on docs (actual time=0.510..0.513 rows=10.00 loops=1)
         Order By: (embedding <-> (InitPlan 1).col1)
 Execution Time: 0.525 ms
```

Two fixes:

1. Rebuild the index with the operator class for the distance you mean: `USING hnsw (embedding vector_cosine_ops)`. Do this when the model's documentation recommends cosine distance.
2. Change the query to `<->`. For vectors normalized to length 1, as these are, Euclidean and cosine distance produce the same order, so the results don't change.

Either way, add a check that fails if the search query's plan has no index scan, for example a test that runs `EXPLAIN` on the real query against a table with enough rows. A silent fallback to a sequential scan is exactly the kind of mistake that only shows up in production.
