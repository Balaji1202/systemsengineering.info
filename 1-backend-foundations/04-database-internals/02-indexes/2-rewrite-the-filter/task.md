importance: 4

---

# Why is the date index ignored?

A daily report counts orders per day:

```sql
CREATE INDEX orders_created_idx ON orders (created_at);

SELECT count(*) FROM orders WHERE created_at::date = date '2026-12-01';
```

`EXPLAIN ANALYZE` shows a sequential scan over five million rows although `orders_created_idx` exists. Explain why, and rewrite the condition so the index is used, without creating another index. Compare the two execution times.
