The index is sorted by `created_at`, but the condition compares `created_at::date`, an expression computed from the column. Postgres can't search a sorted list of timestamps for "values whose date part equals X" without computing the expression for every row, so it scans the table:

```
 Parallel Seq Scan on orders  (actual time=0.057..130.705 rows=4609.00 loops=3)
   Filter: ((created_at)::date = '2026-12-01'::date)
   Rows Removed by Filter: 1662058
 Execution Time: 132.749 ms
```

Rewrite it as a half-open range on the column itself:

```sql
SELECT count(*) FROM orders
WHERE created_at >= timestamptz '2026-12-01' AND created_at < timestamptz '2026-12-02';
```

```
 Aggregate  (actual time=1.143..1.143 rows=1.00 loops=1)
   ->  Index Only Scan using orders_created_idx on orders  (actual time=0.038..0.813 rows=13827.00 loops=1)
         Index Cond: ((created_at >= '2026-12-01 00:00:00+00'::timestamp with time zone) AND (created_at < '2026-12-02 00:00:00+00'::timestamp with time zone))
 Execution Time: 1.149 ms
```

From 133 ms to about 1 ms in a typical run. The half-open form (`>=` start, `<` next start) never double-counts a row at midnight, unlike `BETWEEN`.

There's a second difference: `created_at::date` converts using the session's time zone, so the "same" query gives different answers on servers configured differently. The range makes the time zone explicit in the literals. The alternative, an expression index on `(created_at::date)`, isn't even allowed, because that cast depends on the time zone setting and so isn't immutable.

Note: the first query counted 13,827 rows (3 × 4,609) and so does the second, because this server runs in UTC. On a server with another `TimeZone` setting they would disagree.
