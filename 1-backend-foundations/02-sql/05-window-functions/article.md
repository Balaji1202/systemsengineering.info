# Window functions

`GROUP BY` answers questions like "total revenue per customer", but it collapses each group into one row: you lose the individual orders. Many real questions need both. "Show each order **and** the customer's running total so far." "Show each customer's **latest** order." "How many days since this customer's **previous** order?" In JavaScript you'd loop over a sorted array and keep a variable from the previous iteration.

**Window functions** do this in SQL. They compute a value over a set of rows related to the current row (its **window**) without merging those rows together. This article uses the shop database from [SELECT basics](info:select-basics) and builds on [Aggregation](info:aggregation) and [CTEs](info:subqueries-ctes).

## OVER turns an aggregate into a window function

Put `OVER (...)` after an aggregate, and it's computed over a window instead of collapsing rows:

```sql
SELECT name, category, price,
       round(avg(price) OVER (), 2)                      AS avg_all,
       round(avg(price) OVER (PARTITION BY category), 2) AS avg_category
FROM products
ORDER BY category, price;
```

```
        name         | category  | price  | avg_all | avg_category
---------------------+-----------+--------+---------+--------------
 Brass candle holder | decor     |  18.00 |  152.79 |        18.00
 Oak side table      | furniture | 189.00 |  152.79 |       304.50
 Walnut bookshelf    | furniture | 420.00 |  152.79 |       304.50
 Ceramic lamp        | lighting  |  64.50 |  152.79 |        64.50
 Linen sofa cover    | textiles  |  79.00 |  152.79 |       164.00
 Wool rug            | textiles  | 249.00 |  152.79 |       164.00
 Gift card           | (null)    |  50.00 |  152.79 |        50.00
(7 rows)
```

All seven products are still there. Each row also carries:

- `avg(price) OVER ()`: the average over an empty window definition, meaning all rows of the result.
- `avg(price) OVER (PARTITION BY category)`: the average over the rows with the same category as this row. `PARTITION BY` is like `GROUP BY`, except the rows aren't merged.

Now you can compare each product with its category in one query, for example `price - avg(price) OVER (PARTITION BY category)`.

Window functions run after `WHERE`, `GROUP BY`, and `HAVING`, at the same stage as `SELECT`. They see the rows those clauses produced.

## Running totals

Adding `ORDER BY` inside `OVER` makes the window grow row by row: from the first row of the partition up to the current one. With `sum`, that's a running total. We'll use the order totals from [Aggregation](info:aggregation) as a CTE, counting only paid and shipped orders:

```sql
WITH order_totals AS (
    SELECT o.id, o.customer_id, o.created_at, sum(i.quantity * i.unit_price) AS total
    FROM orders o
    JOIN order_items i ON i.order_id = o.id
    WHERE o.status IN ('paid', 'shipped')
    GROUP BY o.id
)
SELECT id, created_at::date AS day, total,
       sum(total) OVER (ORDER BY created_at) AS running_total
FROM order_totals
ORDER BY created_at;
```

```
 id |    day     | total  | running_total
----+------------+--------+---------------
  1 | 2026-03-02 | 318.00 |        318.00
  3 | 2026-03-15 | 349.00 |        667.00
  4 | 2026-03-20 | 420.00 |       1087.00
  2 | 2026-04-11 |  79.00 |       1166.00
  7 | 2026-04-22 | 222.50 |       1388.50
  9 | 2026-05-01 |  50.00 |       1438.50
 10 | 2026-05-03 | 609.00 |       2047.50
(7 rows)
```

(`created_at::date` converts the timestamp to a date; `::` is PostgreSQL's cast operator.)

Combine `PARTITION BY` and `ORDER BY` and the running total restarts for each customer. Replace the final `SELECT` of the query above with:

```sql
SELECT customer_id, id, total,
       sum(total) OVER (PARTITION BY customer_id ORDER BY created_at) AS customer_running
FROM order_totals
ORDER BY customer_id, created_at;
```

```
 customer_id | id | total  | customer_running
-------------+----+--------+------------------
           1 |  1 | 318.00 |           318.00
           1 |  2 |  79.00 |           397.00
           1 | 10 | 609.00 |          1006.00
           2 |  3 | 349.00 |           349.00
           3 |  4 | 420.00 |           420.00
           5 |  7 | 222.50 |           222.50
           8 |  9 |  50.00 |            50.00
(7 rows)
```

The share of the total works the same way: `round(100 * total / sum(total) OVER (), 1)` gives each order's percentage of all revenue, with no subquery. The three largest orders:

```
 id | total  | pct_of_revenue
----+--------+----------------
 10 | 609.00 |           29.7
  4 | 420.00 |           20.5
  3 | 349.00 |           17.0
(3 rows)
```

## Ranking: ROW_NUMBER, RANK, DENSE_RANK

Three functions number the rows of a window in the window's `ORDER BY` order. They differ only in how they treat ties. Rank products by units sold:

```sql
WITH sold AS (
    SELECT p.name, sum(i.quantity) AS units
    FROM products p
    JOIN order_items i ON i.product_id = p.id
    GROUP BY p.id
)
SELECT name, units,
       row_number() OVER (ORDER BY units DESC) AS row_number,
       rank()       OVER (ORDER BY units DESC) AS rank,
       dense_rank() OVER (ORDER BY units DESC) AS dense_rank
FROM sold
ORDER BY units DESC, name;
```

```
       name       | units | row_number | rank | dense_rank
------------------+-------+------------+------+------------
 Ceramic lamp     |     4 |          1 |    1 |          1
 Gift card        |     3 |          2 |    2 |          2
 Linen sofa cover |     3 |          3 |    2 |          2
 Oak side table   |     3 |          4 |    2 |          2
 Walnut bookshelf |     2 |          6 |    5 |          3
 Wool rug         |     2 |          5 |    5 |          3
(6 rows)
```

- `row_number()` gives every row a distinct number, 1, 2, 3, and so on, even when rows tie.
- `rank()` gives tied rows the same rank and then skips: three products share rank 2, so the next rank is 5, as in a sports league.
- `dense_rank()` gives ties the same rank without gaps: the next rank is 3.

```warn header="row_number() among ties is arbitrary"
Look at the bookshelf and the rug: row numbers 6 and 5, the opposite of their alphabetical order. Among rows that tie on the window's `ORDER BY`, `row_number()` assigns numbers in whatever order the rows happen to arrive, and that can change between runs. Your run may number them the other way around. If the numbering matters, add a tiebreaker inside the window: `OVER (ORDER BY units DESC, name)`.
```

## Top N per group

The most common use of `row_number()` is picking the first row of each group, like each customer's latest order. Number the orders within each customer, newest first, then keep number 1:

```sql
SELECT *
FROM (
    SELECT customer_id, id, status, created_at::date AS day,
           row_number() OVER (PARTITION BY customer_id ORDER BY created_at DESC) AS rn
    FROM orders
) t
WHERE rn = 1
ORDER BY customer_id;
```

```
 customer_id | id |  status   |    day     | rn
-------------+----+-----------+------------+----
           1 | 10 | shipped   | 2026-05-03 |  1
           2 |  3 | shipped   | 2026-03-15 |  1
           3 |  5 | refunded  | 2026-04-02 |  1
           4 |  6 | pending   | 2026-04-20 |  1
           5 |  7 | paid      | 2026-04-22 |  1
           7 |  8 | cancelled | 2026-04-25 |  1
           8 |  9 | shipped   | 2026-05-01 |  1
(7 rows)
```

Why the subquery? You can't filter on a window function in `WHERE` of the same query, because `WHERE` runs before window functions are computed:

```sql
SELECT customer_id, id, row_number() OVER w
FROM orders
WHERE row_number() OVER w = 1
WINDOW w AS (PARTITION BY customer_id ORDER BY created_at DESC);
```

```
ERROR:  window functions are not allowed in WHERE
LINE 3: WHERE row_number() OVER w = 1
              ^
```

(The `WINDOW` clause names a window definition so several functions can share it.) Compute the window function in a subquery or CTE, then filter in the outer query. Change `rn = 1` to `rn <= 3` for each customer's three latest orders.

```smart header="DISTINCT ON"
PostgreSQL also has a shortcut for "first row per group": `SELECT DISTINCT ON (customer_id) ... ORDER BY customer_id, created_at DESC` keeps the first row for each `customer_id` in that sort order. It's concise but PostgreSQL-specific, and it can only give you the top one; `row_number()` works in every major database and for top N.
```

## LAG and LEAD: the previous and next row

`lag(x)` returns `x` from the previous row of the window, and `lead(x)` from the next one. They're how you compare a row with its neighbor. Days between each customer's orders:

```sql
SELECT customer_id, id, created_at::date AS day,
       lag(created_at::date) OVER (PARTITION BY customer_id ORDER BY created_at) AS prev_day,
       created_at::date
         - lag(created_at::date) OVER (PARTITION BY customer_id ORDER BY created_at) AS days_since
FROM orders
WHERE customer_id IN (1, 3)
ORDER BY customer_id, created_at;
```

```
 customer_id | id |    day     |  prev_day  | days_since
-------------+----+------------+------------+------------
           1 |  1 | 2026-03-02 | (null)     |     (null)
           1 |  2 | 2026-04-11 | 2026-03-02 |         40
           1 | 10 | 2026-05-03 | 2026-04-11 |         22
           3 |  4 | 2026-03-20 | (null)     |     (null)
           3 |  5 | 2026-04-02 | 2026-03-20 |         13
(5 rows)
```

The first row of each partition has no previous row, so `lag` returns `NULL`. (Subtracting two dates in PostgreSQL gives a number of days.) `lag(x, 2)` looks two rows back, and `lag(x, 1, 0)` returns `0` instead of `NULL` when there's no previous row.

## The default frame and ties

When a window has an `ORDER BY`, aggregates like `sum` use a **frame**: the rows from the start of the partition up to the current row. Exactly which rows count as "up to the current row" has a subtlety. The default frame includes all rows that **tie** with the current row on the `ORDER BY` value, not just the rows before it.

A running total of units sold, ordered by units:

```sql
WITH sold AS (
    SELECT p.name, sum(i.quantity) AS units
    FROM products p
    JOIN order_items i ON i.product_id = p.id
    GROUP BY p.id
)
SELECT name, units,
       sum(units) OVER (ORDER BY units DESC) AS default_frame,
       sum(units) OVER (ORDER BY units DESC, name
                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS rows_frame
FROM sold
ORDER BY units DESC, name;
```

```
       name       | units | default_frame | rows_frame
------------------+-------+---------------+------------
 Ceramic lamp     |     4 |             4 |          4
 Gift card        |     3 |            13 |          7
 Linen sofa cover |     3 |            13 |         10
 Oak side table   |     3 |            13 |         13
 Walnut bookshelf |     2 |            17 |         15
 Wool rug         |     2 |            17 |         17
(6 rows)
```

With the default frame, the three products tied at 3 units all get 13: each includes all its ties. `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW` counts physical rows instead, giving a true row-by-row running total, and the tiebreaker `name` makes the order of tied rows stable.

```warn header="Running totals over non-unique orderings"
If the column in the window's `ORDER BY` can have duplicates (two orders at the same timestamp, two products with equal sales), the default frame lumps ties together. For a row-by-row running total, order by something unique and, to be explicit, write `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`.
```

## Summary

- A window function computes over rows related to the current row without collapsing them: `function(...) OVER (PARTITION BY ... ORDER BY ...)`.
- `PARTITION BY` splits rows into independent windows, like `GROUP BY` without merging.
- `ORDER BY` inside `OVER` makes aggregates cumulative: `sum(x) OVER (ORDER BY t)` is a running total.
- `row_number()`, `rank()`, and `dense_rank()` number rows and differ only on ties; add a tiebreaker for stable results.
- For top N per group, compute `row_number()` in a subquery or CTE and filter outside it: window functions aren't allowed in `WHERE`.
- `lag()` and `lead()` read the previous and next row, for differences between neighbors.
- The default frame includes ties; use `ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW` with a unique order for row-by-row totals.
