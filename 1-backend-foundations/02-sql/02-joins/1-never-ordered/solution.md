Left join products to order items, and keep the products with no match:

```sql
SELECT p.sku, p.name
FROM products p
LEFT JOIN order_items i ON i.product_id = p.id
WHERE i.order_id IS NULL;
```

```
   sku   |        name
---------+---------------------
 DEC-001 | Brass candle holder
(1 row)
```

`i.order_id` can't be `NULL` in a real order item (it's part of the primary key), so a `NULL` there can only mean "no matching row". An inner join couldn't answer this question at all: it only ever returns products that *do* have a match.
