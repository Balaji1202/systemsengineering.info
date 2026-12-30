Aggregate by month in a CTE, then compare each month with the previous one using `lag`. A named window avoids repeating the definition:

```sql
WITH monthly AS (
    SELECT date_trunc('month', o.created_at)::date AS month,
           sum(i.quantity * i.unit_price)           AS revenue
    FROM orders o
    JOIN order_items i ON i.order_id = o.id
    WHERE o.status IN ('paid', 'shipped')
    GROUP BY 1
)
SELECT month, revenue,
       lag(revenue) OVER w                 AS previous,
       revenue - lag(revenue) OVER w       AS change,
       round(100.0 * (revenue - lag(revenue) OVER w) / lag(revenue) OVER w, 1) AS change_pct
FROM monthly
WINDOW w AS (ORDER BY month)
ORDER BY month;
```

```
   month    | revenue | previous | change  | change_pct
------------+---------+----------+---------+------------
 2026-03-01 | 1087.00 |   (null) |  (null) |     (null)
 2026-04-01 |  301.50 |  1087.00 | -785.50 |      -72.3
 2026-05-01 |  659.00 |   301.50 |  357.50 |      118.6
(3 rows)
```

`GROUP BY 1` groups by the first column of the `SELECT` list. The first month has no previous month, so the comparison columns are `NULL`, which is honest: there's nothing to compare with.

Two things to watch in real data:

- **Missing months.** If a month had no orders at all, it wouldn't appear in `monthly`, and `lag` would compare with two months earlier. To avoid that, generate every month with `generate_series` and `LEFT JOIN` the revenue onto it.
- **Division by zero.** If the previous month's revenue could be 0, divide by `nullif(lag(revenue) OVER w, 0)`, which turns 0 into `NULL` and the percentage into `NULL` instead of an error.
