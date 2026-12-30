```sql
WITH items AS (
    SELECT order_id, sum(quantity * unit_price) AS items_total
    FROM order_items
    GROUP BY order_id
), captured AS (
    SELECT order_id, sum(amount) AS paid
    FROM payments
    WHERE status = 'captured'
    GROUP BY order_id
)
SELECT o.id, o.status, i.items_total, coalesce(c.paid, 0) AS paid
FROM orders o
JOIN items i         ON i.order_id = o.id
LEFT JOIN captured c ON c.order_id = o.id
WHERE i.items_total <> coalesce(c.paid, 0)
ORDER BY o.id;
```

```
 id |  status   | items_total | paid
----+-----------+-------------+------
  5 | refunded  |       59.00 |    0
  6 | pending   |      189.00 |    0
  8 | cancelled |      249.00 |    0
(3 rows)
```

Each CTE has exactly one row per order, so joining them can't multiply anything. Order 1 (two items, one payment) and order 4 (one item, a failed and a captured payment) both reconcile correctly and don't appear.

`captured` is joined with `LEFT JOIN` because some orders have no captured payment; `coalesce` turns the missing amount into 0 so the comparison works. Without it, `189.00 <> NULL` would be `NULL` and order 6 would silently disappear from the report, the opposite of what finance wants.

None of the three rows is a real problem: a refunded, a pending, and a cancelled order are all expected to have nothing captured. A useful next step is to encode that expectation, comparing against `CASE WHEN o.status IN ('paid', 'shipped') THEN i.items_total ELSE 0 END`, so the report lists only genuine mismatches. On this data it would then return no rows, which is exactly what you want a reconciliation report to say.
