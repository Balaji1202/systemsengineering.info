Page 2 skips the first three rows and takes the next three:

```sql
SELECT sku, name, price
FROM products
ORDER BY price, id
LIMIT 3 OFFSET 3;
```

```
   sku   |       name       | price
---------+------------------+--------
 TEX-001 | Linen sofa cover |  79.00
 FUR-001 | Oak side table   | 189.00
 TEX-002 | Wool rug         | 249.00
(3 rows)
```

In general, page `n` (counting from 1) with `size` rows per page is `LIMIT size OFFSET (n - 1) * size`.

The `id` at the end is a tiebreaker. Prices are unique today, but nothing guarantees it: the day someone adds a second product at 79.00, the two can come back in either order, and could differ between the query for page 1 and the query for page 2. One of them might then appear on both pages and the other on neither. Ending the sort with a unique column makes the order fully determined, so every row has exactly one place.
