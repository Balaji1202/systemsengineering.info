```sql
ALTER TABLE orders ADD COLUMN total numeric(10,2);

UPDATE orders o
SET total = t.total
FROM (
    SELECT order_id, sum(quantity * unit_price) AS total
    FROM order_items
    GROUP BY order_id
) t
WHERE t.order_id = o.id;
```

`UPDATE ... FROM` is PostgreSQL's way to update rows using values from another query: each order is matched to its row in `t`.

```sql
SELECT id, total FROM orders ORDER BY id LIMIT 3;
```

```
 id | total
----+--------
  1 | 318.00
  2 |  79.00
  3 | 349.00
(3 rows)
```

Now the "bug": someone changes a quantity and forgets the total.

```sql
UPDATE order_items SET quantity = 3 WHERE order_id = 1 AND product_id = 3;
```

The drift check:

```sql
SELECT o.id, o.total AS stored, sum(i.quantity * i.unit_price) AS actual
FROM orders o
JOIN order_items i ON i.order_id = o.id
GROUP BY o.id
HAVING o.total IS DISTINCT FROM sum(i.quantity * i.unit_price);
```

```
 id | stored | actual
----+--------+--------
  1 | 318.00 | 382.50
(1 row)
```

`IS DISTINCT FROM` also catches orders whose `total` was never filled (`NULL`), which `<>` would skip.

That's the cost of denormalizing: the database accepted the inconsistent state without complaint, because nothing tells it the two values are related. To keep a stored total you'd need every write path to update it in the same transaction, or a trigger on `order_items` that does it for you, plus a scheduled drift check like this one to catch what slips through. Without the stored column, the problem can't exist.
