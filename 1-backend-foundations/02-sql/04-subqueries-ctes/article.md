# Subqueries and CTEs

In code, you break a big computation into steps: compute one value, store it in a variable, use it in the next step. SQL lets you do the same. A **subquery** is a query inside another query, and a **common table expression** (CTE) gives a subquery a name so the rest of the query can use it like a table. With them you can answer questions that take more than one step, such as "orders bigger than average" or "customers who never paid", and fix the double-counting problem from [Aggregation](info:aggregation#joins-that-double-count).

## Scalar subqueries

A subquery that returns a single value can be used wherever a value can. Products priced above the average:

```sql
SELECT avg(price) FROM products;
```

```
         avg
----------------------
 152.7857142857142857
(1 row)
```

```sql
SELECT name, price
FROM products
WHERE price > (SELECT avg(price) FROM products)
ORDER BY price DESC;
```

```
       name       | price
------------------+--------
 Walnut bookshelf | 420.00
 Wool rug         | 249.00
 Oak side table   | 189.00
(3 rows)
```

The inner query runs once and its result is used in the comparison. You can't write `WHERE price > avg(price)`: aggregates aren't allowed in `WHERE`, because it runs before any aggregation.

A scalar subquery must return at most one row and one column. If it returns more than one row, the query fails with an error; if it returns none, the value is `NULL`.

## IN and EXISTS

A subquery that returns a column of values can be used with `IN`. Customers with at least one shipped order:

```sql
SELECT name
FROM customers
WHERE id IN (SELECT customer_id FROM orders WHERE status = 'shipped')
ORDER BY name;
```

```
    name
-------------
 Kenji Sato
 Maya Chen
 Ravi Kumar
 Sofia Rossi
(4 rows)
```

The same question with `EXISTS`, which is true when the subquery returns at least one row:

```sql
SELECT c.name
FROM customers c
WHERE EXISTS (
    SELECT 1 FROM orders o
    WHERE o.customer_id = c.id AND o.status = 'shipped'
)
ORDER BY c.name;
```

Same result. This subquery is **correlated**: it refers to `c.id` from the outer query, so logically it's evaluated once per customer. `SELECT 1` is a convention: `EXISTS` only cares whether a row exists, not what's in it.

Why not a join? `JOIN orders` would return Maya twice, once for each of her shipped orders, and you'd need `DISTINCT` to fix it. `IN` and `EXISTS` ask a yes/no question per row and never duplicate the outer rows. PostgreSQL's planner usually turns both into an efficient join internally (a "semi-join"), so choose the one that reads best.

## The NOT IN trap

Now the opposite: customers who haven't referred anyone. "Customers whose `id` is not in the list of referrers" sounds right:

```sql
SELECT name FROM customers WHERE id NOT IN (SELECT referred_by FROM customers);
```

```
 name
------
(0 rows)
```

No rows at all, though Lucas, Emma, and others clearly referred nobody. The cause is `NULL` again. `referred_by` is `NULL` for customers who weren't referred, so the subquery's list contains `NULL`. `x NOT IN (1, 2, NULL)` means `x <> 1 AND x <> 2 AND x <> NULL`, and `x <> NULL` is `NULL`, so the whole condition is never true. A single `NULL` in the list makes `NOT IN` return nothing.

Use `NOT EXISTS` instead. It asks "does a matching row exist?", which `NULL`s can't confuse:

```sql
SELECT c.name
FROM customers c
WHERE NOT EXISTS (SELECT 1 FROM customers r WHERE r.referred_by = c.id)
ORDER BY c.name;
```

```
    name
-------------
 Aisha Bello
 Emma Wilson
 Kenji Sato
 Lucas Silva
(4 rows)
```

```warn header="Prefer NOT EXISTS to NOT IN with a subquery"
`NOT IN (subquery)` returns no rows at all if the subquery returns even one `NULL`. It works today and breaks the day a nullable column gets its first `NULL`. Use `NOT EXISTS`, or the `LEFT JOIN ... IS NULL` anti-join from [Joins](info:joins#left-join-keeps-unmatched-rows). `NOT IN` with a literal list you wrote yourself, like `NOT IN ('cancelled', 'refunded')`, is fine.
```

## Subqueries in SELECT

A correlated scalar subquery can also compute a column. Each customer's latest order date:

```sql
SELECT c.name,
       (SELECT max(o.created_at) FROM orders o WHERE o.customer_id = c.id) AS last_order
FROM customers c
ORDER BY c.id;
```

```
    name     |       last_order
-------------+------------------------
 Maya Chen   | 2026-05-03 12:15:00+00
 Ravi Kumar  | 2026-03-15 07:10:00+00
 Sofia Rossi | 2026-04-02 18:25:00+00
 Tom Becker  | 2026-04-20 10:00:00+00
 Aisha Bello | 2026-04-22 15:45:00+00
 Lucas Silva | (null)
 Emma Wilson | 2026-04-25 20:00:00+00
 Kenji Sato  | 2026-05-01 03:30:00+00
(8 rows)
```

It reads naturally, and customers without orders get `NULL`, like a left join. For one or two such columns this is fine. For many, a join with `GROUP BY` is usually clearer and faster.

## Subqueries in FROM

A subquery in `FROM` (a **derived table**) produces a temporary result that the outer query treats as a table. It must have an alias. Orders whose total is over 300:

```sql
SELECT t.order_id, t.total
FROM (
    SELECT order_id, sum(quantity * unit_price) AS total
    FROM order_items
    GROUP BY order_id
) AS t
WHERE t.total > 300
ORDER BY t.total DESC;
```

```
 order_id | total
----------+--------
       10 | 609.00
        4 | 420.00
        3 | 349.00
        1 | 318.00
(4 rows)
```

That could also be done with `HAVING`. The real value of derived tables is in building a query in stages, where each stage has one row per something you can name. But nesting quickly gets hard to read, which is what CTEs fix.

## Common table expressions

`WITH name AS (query)` defines a named result at the top, and the main query uses it like a table:

```sql
WITH order_totals AS (
    SELECT order_id, sum(quantity * unit_price) AS total
    FROM order_items
    GROUP BY order_id
)
SELECT order_id, total
FROM order_totals
WHERE total > 300
ORDER BY total DESC;
```

The result is the same as the derived table above. The difference is readability: the query now reads top to bottom, like a sequence of variable assignments. You can define several CTEs separated by commas, and each can use the ones before it:

```sql
WITH order_totals AS (
    SELECT order_id, sum(quantity * unit_price) AS total
    FROM order_items
    GROUP BY order_id
), big_orders AS (
    SELECT order_id FROM order_totals WHERE total > 300
)
SELECT c.name, count(*) AS big_orders
FROM big_orders b
JOIN orders o    ON o.id = b.order_id
JOIN customers c ON c.id = o.customer_id
GROUP BY c.id
ORDER BY big_orders DESC, c.name;
```

```
    name     | big_orders
-------------+------------
 Maya Chen   |          2
 Ravi Kumar  |          1
 Sofia Rossi |          1
(3 rows)
```

CTEs are also the clean fix for the double counting in [Aggregation](info:aggregation#joins-that-double-count): compute one CTE that sums items per order and another that sums payments per order, each with exactly one row per order, and only then join them. The second task below does exactly that.

```smart header="Are CTEs slower?"
In old PostgreSQL versions (before 12), every CTE was computed separately and stored, which could stop the planner from using an index. Since version 12, a CTE that's referenced once and has no side effects is folded into the main query and planned as if you'd written a subquery. You can still force either behavior with `WITH name AS MATERIALIZED (...)` or `AS NOT MATERIALIZED`. Write the clearest query first; check its plan, as in [Query plans](info:query-plans), if it's slow.
```

## Recursive CTEs

Some data is a tree or a chain: categories with parent categories, employees and managers, or our customers and who referred them. A plain join follows one step. To follow the chain all the way, use `WITH RECURSIVE`.

Who is in Aisha's referral chain?

```sql
WITH RECURSIVE chain AS (
    -- start: Aisha herself
    SELECT id, name, referred_by, 1 AS depth
    FROM customers
    WHERE name = 'Aisha Bello'

    UNION ALL

    -- step: the customer who referred the previous one
    SELECT c.id, c.name, c.referred_by, chain.depth + 1
    FROM customers c
    JOIN chain ON c.id = chain.referred_by
)
SELECT depth, name FROM chain ORDER BY depth;
```

```
 depth |    name
-------+-------------
     1 | Aisha Bello
     2 | Tom Becker
     3 | Ravi Kumar
     4 | Maya Chen
(4 rows)
```

A recursive CTE has two parts joined by `UNION ALL`:

1. The **anchor** query runs once and produces the starting rows.
2. The **recursive** query refers to the CTE itself. It runs on the rows produced by the previous round, and its output becomes the input to the next round. It stops when a round produces no rows: Maya's `referred_by` is `NULL`, so the join finds nothing.

Going the other way, from Maya down through everyone she brought in, the step joins on `c.referred_by = tree.id`. Building a path string shows the shape of the tree:

```sql
WITH RECURSIVE tree AS (
    SELECT id, name, 0 AS level, name AS path
    FROM customers
    WHERE name = 'Maya Chen'

    UNION ALL

    SELECT c.id, c.name, t.level + 1, t.path || ' > ' || c.name
    FROM customers c
    JOIN tree t ON c.referred_by = t.id
)
SELECT level, path FROM tree ORDER BY path;
```

```
 level |                       path
-------+---------------------------------------------------
     0 | Maya Chen
     1 | Maya Chen > Ravi Kumar
     2 | Maya Chen > Ravi Kumar > Tom Becker
     3 | Maya Chen > Ravi Kumar > Tom Becker > Aisha Bello
     1 | Maya Chen > Sofia Rossi
     2 | Maya Chen > Sofia Rossi > Kenji Sato
(6 rows)
```

```warn header="Guard against cycles"
If the data contains a cycle (A referred B, and B referred A, through a bad update), a recursive CTE runs forever. Protect queries over data you don't fully control with a depth limit in the recursive part (`WHERE t.level < 20`), or PostgreSQL's `CYCLE` clause, which detects rows already visited.
```

Recursive queries are powerful but rarely needed in everyday application code. Recognize the shape, and reach for it when you see a table that points to itself.

## Summary

- A scalar subquery returns one value and can be used anywhere a value can, for example to compare with an average.
- `IN (subquery)` and `EXISTS` test membership without duplicating outer rows; a correlated subquery refers to the outer row.
- `NOT IN (subquery)` returns nothing if the subquery yields any `NULL`; use `NOT EXISTS`.
- Subqueries in `FROM` and CTEs (`WITH`) build a query in named stages. Aggregate each one-to-many relationship in its own CTE before joining, to avoid double counting.
- `WITH RECURSIVE` follows chains and trees: an anchor query, `UNION ALL`, and a step that joins back to the CTE. Guard against cycles.
