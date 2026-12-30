1. The plan ran in three processes. `loops=398507` on `Memoize` is the total across them: once for every December order (3 × 132,836 ≈ 398,507). `Memoize` is a small cache in front of the inner side, keyed by `customer_id`: if the same customer was looked up recently, it returns the cached result. It hit about 60,000 times per process and missed about 73,600 times. Only the misses reach the index scan, which therefore ran 220,254 times in total.

   0.001 ms per loop × 220,254 loops ≈ 220 ms of work, spread over three processes. That's most of the 180 ms of wall-clock time. A tiny per-loop time multiplied by a big `loops` is the classic thing to miss. Each loop also costs a few page visits (the full plan's `Buffers` show about 660,000 page hits for the index scan alone).

2. With the defaults restored, Postgres chooses a **hash join**:

   ```
    Gather  (actual time=7.753..74.988 rows=99427.00 loops=1)
      ->  Hash Join  (actual time=8.158..71.806 rows=33142.33 loops=3)
            Hash Cond: (o.customer_id = c.id)
            ->  Parallel Seq Scan on orders o  (actual time=0.084..53.819 rows=132835.67 loops=3)
            ->  Hash  (actual time=8.032..8.032 rows=25000.00 loops=3)
                  ->  Seq Scan on customers c  (actual time=0.073..6.123 rows=25000.00 loops=3)
                        Filter: (country = 'DE'::text)
    Execution Time: 76.750 ms
   ```

   It reads the 25,000 German customers once into a hash table (8 ms) and probes it for each order, a memory lookup instead of an index descent. About 77 ms against 180 ms. A nested loop wins when the outer side is small; with 400,000 outer rows, building a hash table once is cheaper. The planner got it right because its estimates were close (`rows=25317` customers estimated, 25,000 actual).
