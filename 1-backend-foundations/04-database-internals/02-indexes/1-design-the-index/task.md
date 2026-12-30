importance: 5

---

# Design the index

The "recent paid orders" widget runs this query on every customer page view:

```sql
SELECT id, created_at, total_cents
FROM orders
WHERE customer_id = 4242 AND status = 'paid'
ORDER BY created_at DESC
LIMIT 10;
```

With only the article's `(customer_id, created_at)` index on the table, run it under `EXPLAIN (ANALYZE, BUFFERS)` and read the plan: which index is used, and what does `Rows Removed by Filter` tell you?

Then design an index that lets Postgres read exactly the ten rows it returns. Create it, show the new plan, and explain your column order. What does the new index cost?
