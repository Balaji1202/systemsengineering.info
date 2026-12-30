The query returns two rows:

```
        name         | category | price
---------------------+----------+-------
 Brass candle holder | decor    | 18.00
 Ceramic lamp        | lighting | 64.50
(2 rows)
```

The **gift card** is missing. Its `category` is `NULL`. `NULL NOT IN ('furniture', 'textiles')` asks "is an unknown value different from both?", and the answer is unknown (`NULL`), so `WHERE` drops the row.

Say explicitly what should happen to rows without a category:

```sql
SELECT name, category, price
FROM products
WHERE category IS NULL OR category NOT IN ('furniture', 'textiles')
ORDER BY name;
```

```
        name         | category | price
---------------------+----------+-------
 Brass candle holder | decor    | 18.00
 Ceramic lamp        | lighting | 64.50
 Gift card           | (null)   | 50.00
(3 rows)
```

Whether the gift card *should* be included is a business question, which is the point: the original query answered it silently, by accident.
