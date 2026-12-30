```sql
SELECT c.name
FROM customers c
WHERE NOT EXISTS (
    SELECT 1
    FROM orders o
    JOIN payments p ON p.order_id = o.id
    WHERE o.customer_id = c.id
      AND p.status = 'captured'
)
ORDER BY c.name;
```

```
    name
-------------
 Emma Wilson
 Lucas Silva
 Tom Becker
(3 rows)
```

Lucas has no orders, Tom's only order is pending, and Emma's only order was cancelled. Sofia had a refunded order, but her other order has a captured payment, so she has paid at some point and isn't listed.

`NOT IN` happens to give the same answer here:

```sql
SELECT name
FROM customers
WHERE id NOT IN (
    SELECT o.customer_id
    FROM orders o
    JOIN payments p ON p.order_id = o.id
    WHERE p.status = 'captured'
)
ORDER BY name;
```

It works because `orders.customer_id` is `NOT NULL`, so the subquery can never return a `NULL`. But that safety depends on a constraint in another table that the query doesn't show. If the subquery is later changed to something that can return a `NULL`, for example via a `LEFT JOIN`, the query silently starts returning no rows. `NOT EXISTS` has no such hidden dependency.
