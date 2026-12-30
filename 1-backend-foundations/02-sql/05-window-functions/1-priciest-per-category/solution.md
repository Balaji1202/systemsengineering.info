Number the products within each category by price, highest first, and keep number 1:

```sql
SELECT category, name, price
FROM (
    SELECT category, name, price,
           row_number() OVER (PARTITION BY category ORDER BY price DESC) AS rn
    FROM products
) t
WHERE rn = 1
ORDER BY price DESC;
```

```
 category  |        name         | price
-----------+---------------------+--------
 furniture | Walnut bookshelf    | 420.00
 textiles  | Wool rug            | 249.00
 lighting  | Ceramic lamp        |  64.50
 (null)    | Gift card           |  50.00
 decor     | Brass candle holder |  18.00
(5 rows)
```

`PARTITION BY category` puts all `NULL` categories in one partition, just as `GROUP BY` does, so the gift card forms its own group.

With a tie for the top price, `row_number()` would pick one of the tied products arbitrarily. To return all of them, use `rank()` instead: tied rows share rank 1.

```sql
           rank() OVER (PARTITION BY category ORDER BY price DESC) AS rn
```

If you want exactly one per category but a predictable one, keep `row_number()` and add a tiebreaker: `ORDER BY price DESC, name`.
