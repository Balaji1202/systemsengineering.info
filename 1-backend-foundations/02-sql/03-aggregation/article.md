# Aggregation

Dashboards are full of numbers like "orders this month", "revenue by category", and "average basket size". You could fetch every order and add them up in Java, but not when there are ten million rows: you'd ship all of them over the network just to get one number. Instead, you ask the database to compute the number and send back one row.

That's **aggregation**: functions that turn many rows into one value, and `GROUP BY`, which does it once per group. This article continues with the shop database from [SELECT basics](info:select-basics) and the joins from [Joins](info:joins).

## Aggregate functions

The five you'll use most are `count`, `sum`, `avg`, `min`, and `max`:

```sql
SELECT count(*) AS orders, min(created_at) AS first, max(created_at) AS last FROM orders;
```

```
 orders |         first          |          last
--------+------------------------+------------------------
     10 | 2026-03-02 11:00:00+00 | 2026-05-03 12:15:00+00
(1 row)
```

```sql
SELECT sum(quantity * unit_price) AS revenue, avg(unit_price) AS avg_unit_price FROM order_items;
```

```
 revenue |    avg_unit_price
---------+----------------------
 2544.50 | 167.9285714285714286
(1 row)
```

Without `GROUP BY`, an aggregate turns the whole table (after `WHERE`) into one row. `avg` of a `numeric` column returns many decimal places; wrap it in `round(avg(unit_price), 2)` for display.

## COUNT(*) vs COUNT(column)

`count` has three forms, and they mean different things:

```sql
SELECT count(*) AS all_rows, count(city) AS with_city, count(DISTINCT country) AS countries
FROM customers;
```

```
 all_rows | with_city | countries
----------+-----------+-----------
        8 |         7 |         7
(1 row)
```

- `count(*)` counts rows.
- `count(city)` counts rows where `city` is **not `NULL`**. Tom has no city, so it's 7.
- `count(DISTINCT country)` counts distinct non-`NULL` values. Two customers are in the US, so it's 7 countries for 8 customers.

All the other aggregates also skip `NULL`s: `avg(x)` is the sum of the non-`NULL` values divided by **their** count, not by the number of rows. Usually that's what you want, but decide consciously. If a missing value should count as zero, write `avg(COALESCE(x, 0))`.

## GROUP BY

`GROUP BY` splits the rows into groups that share the same values in the listed columns, and computes the aggregates once per group:

```sql
SELECT status, count(*)
FROM orders
GROUP BY status
ORDER BY count(*) DESC, status;
```

```
  status   | count
-----------+-------
 shipped   |     5
 paid      |     2
 cancelled |     1
 pending   |     1
 refunded  |     1
(5 rows)
```

One row comes out per group. Combined with a join, this computes the total of each order from its items:

```sql
SELECT o.id, sum(i.quantity * i.unit_price) AS total
FROM orders o
JOIN order_items i ON i.order_id = o.id
GROUP BY o.id
ORDER BY o.id;
```

```
 id | total
----+--------
  1 | 318.00
  2 |  79.00
  3 | 349.00
  4 | 420.00
  5 |  59.00
  6 | 189.00
  7 | 222.50
  8 | 249.00
  9 |  50.00
 10 | 609.00
(10 rows)
```

You can group by an expression too. Orders per month:

```sql
SELECT date_trunc('month', created_at) AS month, count(*)
FROM orders
GROUP BY month
ORDER BY month;
```

```
         month          | count
------------------------+-------
 2026-03-01 00:00:00+00 |     3
 2026-04-01 00:00:00+00 |     5
 2026-05-01 00:00:00+00 |     2
(3 rows)
```

(PostgreSQL lets `GROUP BY` refer to a `SELECT` alias; standard SQL doesn't, so you'll also see the expression repeated.)

## Every column must be grouped or aggregated

Once a query groups, each output row stands for a whole group. A column that isn't in `GROUP BY` could have a different value in each row of the group, so the database refuses to pick one:

```sql
SELECT c.name, o.status
FROM customers c
JOIN orders o ON o.customer_id = c.id
GROUP BY c.id;
```

```
ERROR:  column "o.status" must appear in the GROUP BY clause or be used in an aggregate function
LINE 1: SELECT c.name, o.status
                       ^
```

Maya has three orders with different statuses; which one should the row show? Either group by it too, or aggregate it (`max(o.status)`, `count(*)`, and so on).

Notice that `c.name` was accepted even though only `c.id` is in `GROUP BY`. PostgreSQL knows `id` is the primary key of `customers`, so `name` can only have one value per group. Grouping by the primary key and selecting other columns of the same table is a common, safe idiom.

## WHERE vs HAVING

`WHERE` filters rows **before** grouping. `HAVING` filters groups **after** aggregation, so it can use aggregates. Customers who spent more than 300 on orders that are paid or shipped:

```sql
SELECT c.name, sum(i.quantity * i.unit_price) AS spent
FROM customers c
JOIN orders o      ON o.customer_id = c.id
JOIN order_items i ON i.order_id = o.id
WHERE o.status IN ('paid', 'shipped')
GROUP BY c.id
HAVING sum(i.quantity * i.unit_price) > 300
ORDER BY spent DESC;
```

```
    name     |  spent
-------------+---------
 Maya Chen   | 1006.00
 Sofia Rossi |  420.00
 Ravi Kumar  |  349.00
(3 rows)
```

The logical order from [SELECT basics](info:select-basics#the-order-a-query-runs-in) grows to: `FROM` and joins, `WHERE`, `GROUP BY`, `HAVING`, `SELECT`, `ORDER BY`, `LIMIT`. Put a condition in `WHERE` whenever it doesn't need an aggregate: it removes rows before the work of grouping them.

## Counting with a LEFT JOIN

How many orders does each customer have, including customers with none? Using the left join from [Joins](info:joins):

```sql
SELECT c.name, count(*) AS orders_star, count(o.id) AS orders
FROM customers c
LEFT JOIN orders o ON o.customer_id = c.id
GROUP BY c.id, c.name
ORDER BY c.id;
```

```
    name     | orders_star | orders
-------------+-------------+--------
 Maya Chen   |           3 |      3
 Ravi Kumar  |           1 |      1
 Sofia Rossi |           2 |      2
 Tom Becker  |           1 |      1
 Aisha Bello |           1 |      1
 Lucas Silva |           1 |      0
 Emma Wilson |           1 |      1
 Kenji Sato  |           1 |      1
(8 rows)
```

Lucas has no orders, but `count(*)` says 1. The left join produced one row for him, with `NULL`s on the order side, and `count(*)` counts rows. `count(o.id)` counts only non-`NULL` order ids, so it correctly says 0.

```warn header="After a LEFT JOIN, count a column from the right table"
With a left join, `count(*)` counts the placeholder row as 1. Count a non-nullable column from the right table, usually its primary key, to get 0 for rows without a match.
```

## Joins that double-count

[Joins](info:joins) warned that one-to-many joins repeat rows. Here's what that does to totals. Compare each order's items total with what was paid, in one query:

```sql
SELECT o.id,
       sum(i.quantity * i.unit_price) AS items_total,
       sum(p.amount)                  AS paid
FROM orders o
JOIN order_items i   ON i.order_id = o.id
LEFT JOIN payments p ON p.order_id = o.id
WHERE o.id IN (1, 4)
GROUP BY o.id
ORDER BY o.id;
```

```
 id | items_total |  paid
----+-------------+--------
  1 |      318.00 | 636.00
  4 |      840.00 | 840.00
(2 rows)
```

Both rows are wrong. Order 1 has two items and one payment of 318.00: the join made two rows, each carrying the same payment, so `paid` is doubled. Order 4 has one item and two payments: the item is repeated, so `items_total` is doubled. (And `paid` includes the failed attempt.)

The rule: **aggregate each one-to-many relationship separately, then join the results.** Sum the items per order in one query, the captured payments per order in another, and join those two one-row-per-order results. That's easiest with the subqueries and CTEs of the [next article](info:subqueries-ctes), where this exact reconciliation is a task.

```warn header="Joining two one-to-many tables multiplies rows"
If you join a parent to two different child tables (orders to items **and** to payments), every child row of one is paired with every child row of the other. Sums and counts over the result are inflated. Aggregate each child table on its own first.
```

## SUM of nothing is NULL

What if no rows match?

```sql
SELECT sum(amount) FROM payments WHERE status = 'chargeback';
```

```
  sum
--------
 (null)
(1 row)
```

`count` of no rows is 0, but `sum`, `avg`, `min`, and `max` of no rows are `NULL`. If your Java code reads that as a `BigDecimal`, it gets `null`, not zero. Use `COALESCE` when zero is the right answer:

```sql
SELECT coalesce(sum(amount), 0) AS total FROM payments WHERE status = 'chargeback';
```

```
 total
-------
     0
(1 row)
```

## Conditional aggregates with FILTER

To compute several counts over different subsets in one pass, add `FILTER (WHERE ...)` to an aggregate:

```sql
SELECT count(*) FILTER (WHERE status = 'shipped')                 AS shipped,
       count(*) FILTER (WHERE status IN ('cancelled', 'refunded')) AS lost,
       count(*)                                                    AS total
FROM orders;
```

```
 shipped | lost | total
---------+------+-------
       5 |    2 |    10
(1 row)
```

`FILTER` is standard SQL and supported by PostgreSQL. In databases without it, you'll see the same thing written as `sum(CASE WHEN status = 'shipped' THEN 1 ELSE 0 END)`.

## Summary

- Aggregates (`count`, `sum`, `avg`, `min`, `max`) turn many rows into one; `GROUP BY` does it once per group.
- `count(*)` counts rows, `count(col)` counts non-`NULL` values, `count(DISTINCT col)` counts distinct non-`NULL` values. Other aggregates skip `NULL`s too.
- Every selected column must be in `GROUP BY` or inside an aggregate (grouping by a primary key covers the rest of that table's columns).
- `WHERE` filters rows before grouping; `HAVING` filters groups after.
- After a `LEFT JOIN`, count a column from the right table, not `*`.
- Joining a parent to two child tables multiplies rows and inflates totals; aggregate each child separately first.
- `sum` of no rows is `NULL`; use `COALESCE(sum(...), 0)` when you mean zero.
