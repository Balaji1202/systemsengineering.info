importance: 5

---

# Read the loops

German customers' December orders:

```sql
SET enable_hashjoin = off;
SET enable_mergejoin = off;
EXPLAIN (ANALYZE)
SELECT c.name, o.id, o.total_cents
FROM customers c JOIN orders o ON o.customer_id = c.id
WHERE c.country = 'DE' AND o.created_at > '2026-12-01';
```

With hash and merge joins switched off, a typical run gives this plan (trimmed):

```
 Gather  (actual time=5.594..152.322 rows=99427.00 loops=1)
   Workers Launched: 2
   ->  Nested Loop  (actual time=4.354..142.989 rows=33142.33 loops=3)
         ->  Parallel Seq Scan on orders o  (actual time=3.725..47.079 rows=132835.67 loops=3)
               Filter: (created_at > '2026-12-01 00:00:00+00'::timestamp with time zone)
         ->  Memoize  (actual time=0.001..0.001 rows=0.25 loops=398507)
               Cache Key: o.customer_id
               Hits: 59902  Misses: 73651  Evictions: 0  Overflows: 0  Memory Usage: 5827kB
               ->  Index Scan using customers_pkey on customers c  (actual time=0.001..0.001 rows=0.25 loops=220254)
                     Index Cond: (id = o.customer_id)
                     Filter: (country = 'DE'::text)
                     Rows Removed by Filter: 1
 Execution Time: 180.004 ms
```

A teammate says: "The customer lookup takes 0.001 ms, so it can't be the problem."

1. How many times did the customer lookup run, and roughly how much time does it account for? What is `Memoize` doing?
2. Run the query again with `RESET enable_hashjoin; RESET enable_mergejoin;`. Which plan does Postgres choose, and why is it better here?
