importance: 4

---

# Where does the estimate come from?

Look at what the planner knows about `orders.status`:

```sql
SELECT most_common_vals, most_common_freqs, n_distinct
FROM pg_stats
WHERE tablename = 'orders' AND attname = 'status';

SELECT reltuples FROM pg_class WHERE relname = 'orders';
```

Using only these two results, predict the `rows=` estimate of the top node in:

```sql
EXPLAIN SELECT * FROM orders WHERE status = 'pending';
EXPLAIN SELECT * FROM orders WHERE status = 'refunded';
```

Then run both and check your prediction. How far is the first estimate from the true count? Why is the second one so low, and when could that become a problem?
