# Joins

An API often returns an order with the customer nested inside it: `{ id: 1, status: "shipped", customer: { name: "Maya Chen" } }`. A relational database doesn't store it that way. The order row holds only `customer_id = 1`, and the customer lives in its own table, once. That's deliberate: if Maya changes her email, there's one row to update, not one copy per order. [Schema design](info:schema-design) explains the reasoning.

The price is that answering "who placed order 1?" means combining rows from two tables. That's a **join**, and it's the most important thing SQL does. This article uses the shop database from [SELECT basics](info:select-basics).

## INNER JOIN

List every order with the name of the customer who placed it:

```sql
SELECT orders.id, customers.name, orders.status
FROM orders
JOIN customers ON customers.id = orders.customer_id
ORDER BY orders.id;
```

```
 id |    name     |  status
----+-------------+-----------
  1 | Maya Chen   | shipped
  2 | Maya Chen   | paid
  3 | Ravi Kumar  | shipped
  4 | Sofia Rossi | shipped
  5 | Sofia Rossi | refunded
  6 | Tom Becker  | pending
  7 | Aisha Bello | paid
  8 | Emma Wilson | cancelled
  9 | Kenji Sato  | shipped
 10 | Maya Chen   | shipped
(10 rows)
```

`JOIN customers ON condition` says: for each row of `orders`, find the rows of `customers` where the condition is true, and produce one combined row for each match. `JOIN` on its own means `INNER JOIN`: rows without a match on either side are left out.

Because both tables have an `id` column, every column is written as `table.column`. That's verbose, so in practice each table gets a short **alias**:

```sql
SELECT o.id, c.name, o.status
FROM orders o
JOIN customers c ON c.id = o.customer_id
ORDER BY o.id;
```

Same result. Use aliases in every multi-table query, and prefix every column with one, even when the name is unambiguous. The query still works when someone later adds a column with the same name to the other table.

## Joining several tables

Joins chain. To list the products in Maya's orders, go from `orders` to `order_items` to `products`:

```sql
SELECT o.id AS order_id, p.name AS product, i.quantity, i.unit_price
FROM orders o
JOIN order_items i ON i.order_id = o.id
JOIN products p    ON p.id = i.product_id
WHERE o.customer_id = 1
ORDER BY o.id, p.name;
```

```
 order_id |     product      | quantity | unit_price
----------+------------------+----------+------------
        1 | Ceramic lamp     |        2 |      64.50
        1 | Oak side table   |        1 |     189.00
        2 | Linen sofa cover |        1 |      79.00
       10 | Oak side table   |        1 |     189.00
       10 | Walnut bookshelf |        1 |     420.00
(5 rows)
```

Notice that the result has one row per **order item**, not per order: order 1 appears twice because it has two items. A join produces one row for every matching combination. Keep asking "what does one row of this result represent?" It's the most useful question in SQL, and the next sections show what happens when you forget it.

## LEFT JOIN keeps unmatched rows

An inner join drops rows that have no match. Sometimes that's exactly what you want, and sometimes it hides the most interesting rows. List every customer with their orders:

```sql
SELECT c.name, o.id AS order_id, o.status
FROM customers c
LEFT JOIN orders o ON o.customer_id = c.id
ORDER BY c.id, o.id;
```

```
    name     | order_id |  status
-------------+----------+-----------
 Maya Chen   |        1 | shipped
 Maya Chen   |        2 | paid
 Maya Chen   |       10 | shipped
 Ravi Kumar  |        3 | shipped
 Sofia Rossi |        4 | shipped
 Sofia Rossi |        5 | refunded
 Tom Becker  |        6 | pending
 Aisha Bello |        7 | paid
 Lucas Silva |   (null) | (null)
 Emma Wilson |        8 | cancelled
 Kenji Sato  |        9 | shipped
(11 rows)
```

`LEFT JOIN` (short for `LEFT OUTER JOIN`) keeps every row from the table on the left, the one before `JOIN`. When a row has no match, the columns from the right table are filled with `NULL`. Lucas Silva has no orders, so he appears once with `NULL`s.

That gives you a standard pattern for "rows that have no match", called an **anti-join**: left join, then keep the rows where the right side is `NULL`:

```sql
SELECT c.name
FROM customers c
LEFT JOIN orders o ON o.customer_id = c.id
WHERE o.id IS NULL;
```

```
    name
-------------
 Lucas Silva
(1 row)
```

Test a column that can't be `NULL` in a real match, such as the primary key `o.id`. Testing a nullable column like `o.status` would work here, but in general can't tell "no match" from "matched a row whose value is `NULL`". [Subqueries and CTEs](info:subqueries-ctes) shows another way to write this with `NOT EXISTS`.

`RIGHT JOIN` is the mirror image, keeping every row from the right table. It's rarely used, because you can always swap the tables and use `LEFT JOIN`, which reads more naturally. `FULL JOIN` keeps unmatched rows from both sides, which is mainly useful for comparing two data sets.

## The LEFT JOIN trap: filtering in WHERE

Now list every customer with their **shipped** orders, still including customers who have none. The obvious query:

```sql
SELECT c.name, o.id AS order_id
FROM customers c
LEFT JOIN orders o ON o.customer_id = c.id
WHERE o.status = 'shipped'
ORDER BY c.id, o.id;
```

```
    name     | order_id
-------------+----------
 Maya Chen   |        1
 Maya Chen   |       10
 Ravi Kumar  |        3
 Sofia Rossi |        4
 Kenji Sato  |        9
(5 rows)
```

Lucas, Tom, Aisha, and Emma are gone. Remember the logical order: `FROM` with its joins runs first, then `WHERE`. The left join did keep Lucas, with `o.status` set to `NULL`, but then `WHERE o.status = 'shipped'` compared `NULL` with `'shipped'`, got `NULL`, and dropped the row. Tom's, Aisha's, and Emma's orders aren't shipped, so they were dropped too. The `LEFT JOIN` quietly became an inner join.

The fix is to move the condition on the right table into `ON`. Then it decides which orders *match*, and customers without a matching order are still kept:

```sql
SELECT c.name, o.id AS order_id
FROM customers c
LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'shipped'
ORDER BY c.id, o.id;
```

```
    name     | order_id
-------------+----------
 Maya Chen   |        1
 Maya Chen   |       10
 Ravi Kumar  |        3
 Sofia Rossi |        4
 Tom Becker  |   (null)
 Aisha Bello |   (null)
 Lucas Silva |   (null)
 Emma Wilson |   (null)
 Kenji Sato  |        9
(9 rows)
```

```warn header="Conditions on the right table of a LEFT JOIN go in ON"
In a `LEFT JOIN`, a condition on the right-hand table belongs in `ON`. In `WHERE` it removes the rows the left join was meant to keep. The only right-table condition that belongs in `WHERE` is the anti-join's `IS NULL` test. Conditions on the left table go in `WHERE` as usual.
```

## Joins multiply rows

Order 4 has two payments: a failed attempt and a successful one. Join orders to payments:

```sql
SELECT o.id, o.status, p.amount, p.status AS payment_status
FROM orders o
JOIN payments p ON p.order_id = o.id
WHERE o.id IN (3, 4)
ORDER BY o.id, p.id;
```

```
 id | status  | amount | payment_status
----+---------+--------+----------------
  3 | shipped | 349.00 | captured
  4 | shipped | 420.00 | failed
  4 | shipped | 420.00 | captured
(3 rows)
```

Order 4 now appears twice. That's correct for this question (one row per payment), but it's a trap as soon as you count or sum: anything you add up per order is now counted twice for order 4. Join `order_items` as well, and every item is repeated once per payment. The next article, [Aggregation](info:aggregation), shows how this inflates totals and how to avoid it.

When a join returns more rows than you expected, look for a one-to-many relationship you didn't think about.

## Self joins

A table can be joined to itself. `customers.referred_by` points to another row in `customers`, so to show who referred whom, join `customers` to `customers` under two different aliases:

```sql
SELECT c.name, r.name AS referred_by
FROM customers c
JOIN customers r ON r.id = c.referred_by
ORDER BY c.id;
```

```
    name     | referred_by
-------------+-------------
 Ravi Kumar  | Maya Chen
 Sofia Rossi | Maya Chen
 Tom Becker  | Ravi Kumar
 Aisha Bello | Tom Becker
 Kenji Sato  | Sofia Rossi
(5 rows)
```

`c` is the customer and `r` is the referrer. Nothing special happens: it's an ordinary join that happens to use the same table twice. To follow a whole chain of referrals (Aisha was referred by Tom, who was referred by Ravi, who was referred by Maya), you need a recursive query, covered in [Subqueries and CTEs](info:subqueries-ctes).

## CROSS JOIN

`CROSS JOIN` has no condition: it pairs every row on the left with every row on the right. 8 customers and 7 products give 56 rows. It's occasionally useful, for example to build a grid of every product in every month, but more often it appears by accident, when a join condition is missing or wrong and a query suddenly returns millions of rows. If a result is suspiciously large, check every `ON`.

## Summary

- A join combines rows from two tables where the `ON` condition is true, producing one row per matching combination.
- `JOIN` (inner) drops rows without a match; `LEFT JOIN` keeps every row from the left table and fills missing right-side columns with `NULL`.
- Find rows with no match with `LEFT JOIN ... WHERE right.id IS NULL`.
- In a `LEFT JOIN`, put conditions on the right table in `ON`, not `WHERE`, or the left join turns into an inner join.
- One-to-many joins repeat rows on the "one" side; anything you sum afterwards can be counted more than once.
- Use short table aliases and prefix every column. Ask what one row of the result represents.
