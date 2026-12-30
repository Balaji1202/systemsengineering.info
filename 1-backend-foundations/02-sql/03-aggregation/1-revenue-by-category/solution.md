```sql
SELECT coalesce(p.category, 'uncategorized') AS category,
       sum(i.quantity)                       AS units,
       sum(i.quantity * i.unit_price)        AS revenue
FROM order_items i
JOIN products p ON p.id = i.product_id
JOIN orders o   ON o.id = i.order_id
WHERE o.status IN ('paid', 'shipped')
GROUP BY p.category
ORDER BY revenue DESC;
```

```
   category    | units | revenue
---------------+-------+---------
 furniture     |     4 | 1218.00
 textiles      |     4 |  486.00
 lighting      |     3 |  193.50
 uncategorized |     3 |  150.00
(4 rows)
```

Points to check in your answer:

- **Revenue uses `i.unit_price`, not `p.price`.** The order item records what the customer actually paid. The current product price may have changed since.
- **`GROUP BY` puts all `NULL` categories in one group.** Even though `NULL = NULL` isn't true in a `WHERE`, grouping treats `NULL`s as equal, so the gift cards form a single group, which `coalesce` then labels.
- **The status filter is in `WHERE`**, because it's about individual orders, not about groups.
- **Decor is missing**, because the brass candle holder was never sold. To list every category including those with no sales, you'd start from `products` and `LEFT JOIN` the items and orders, putting the status condition in `ON`, and use `coalesce(sum(...), 0)`.
