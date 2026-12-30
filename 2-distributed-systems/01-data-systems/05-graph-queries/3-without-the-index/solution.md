In typical runs, the recursive query went from about 6 ms to between 30 and 60 ms. That's less dramatic than you might expect. `EXPLAIN ANALYZE` shows why:

```
 Hash Join (actual time=2.209..9.594 rows=3267.83 loops=6)
   ->  Seq Scan on emp e (actual time=0.001..4.453 rows=200000.00 loops=6)
   ->  WorkTable Scan on reports r (actual time=0.000..0.083 rows=3268.00 loops=6)
```

The planner switched to a **hash join** for the recursive step: it scans the 200,000-row table once per level (`loops=6`) and matches each batch in memory. Six sequential scans of a small table are still fast.

The Java loop suffers far more. Each of its nearly 20,000 queries (`WHERE manager_id = ?`) now has to scan the whole table, because a single value has nothing to hash-join against. One such query took about 3.6 ms instead of a few hundredths of a millisecond, so the loop goes from under a second to over a minute.

That's the declarative advantage again: when the access path changed, the database chose a different plan for the recursive query by itself. The loop had fixed the strategy in application code. Recreate the index when you're done: `CREATE INDEX emp_manager_idx ON emp(manager_id);`.
