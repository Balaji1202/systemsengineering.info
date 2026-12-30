# SELECT basics

"Show the ten most recent paid orders" is a filter, a sort, and a limit. In Java you'd write a loop or a stream over a list. SQL does the same thing on the database server, over tables that may hold millions of rows, and you describe *what* you want instead of *how* to loop. The database works out how.

SQL is the one language every backend engineer reads and writes every week, whatever framework sits on top. ORMs such as JPA generate it, but when a page is slow or a number is wrong, you'll be reading the SQL they produced. This chapter teaches SQL from zero on PostgreSQL 18, with one small shop database used throughout.

## The shop database

The shop has five tables:

![The shop schema: customers, orders, order_items, products, and payments](select-basics-schema.svg)

- `customers`: people with an account. A customer may have been **referred by** another customer.
- `products`: what the shop sells, each with a unique `sku` (stock-keeping unit) code and a price.
- `orders`: one row per order, belonging to one customer, with a `status`.
- `order_items`: the lines of an order: which product, how many, and the price paid for each.
- `payments`: attempts to pay for an order. An order can have several (a failed attempt, then a successful one) or none.

The arrows are **foreign keys**: `orders.customer_id` holds the `id` of a row in `customers`, and so on. [Joins](info:joins) shows how to follow them, and [Schema design](info:schema-design) explains the keys and constraints in the script below.

## Load the data

Save this as `shop.sql` in your working folder from [Setup](info:setup). You don't need to understand every line yet; `CREATE TABLE` defines a table and `INSERT` adds rows.

```sql
-- shop.sql: the schema and data used throughout the SQL chapter.
-- Running it again drops the tables and starts fresh.

DROP TABLE IF EXISTS payments, order_items, orders, products, customers;

CREATE TABLE customers (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email       text        NOT NULL UNIQUE,
    name        text        NOT NULL,
    country     text        NOT NULL,
    city        text,
    referred_by bigint      REFERENCES customers (id),
    created_at  timestamptz NOT NULL
);

CREATE TABLE products (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku      text          NOT NULL UNIQUE,
    name     text          NOT NULL,
    category text,
    price    numeric(10,2) NOT NULL CHECK (price >= 0)
);

CREATE TABLE orders (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id bigint      NOT NULL REFERENCES customers (id),
    status      text        NOT NULL
                CHECK (status IN ('pending', 'paid', 'shipped', 'cancelled', 'refunded')),
    created_at  timestamptz NOT NULL
);

CREATE TABLE order_items (
    order_id   bigint        NOT NULL REFERENCES orders (id),
    product_id bigint        NOT NULL REFERENCES products (id),
    quantity   integer       NOT NULL CHECK (quantity > 0),
    unit_price numeric(10,2) NOT NULL,
    PRIMARY KEY (order_id, product_id)
);

CREATE TABLE payments (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id bigint        NOT NULL REFERENCES orders (id),
    amount   numeric(10,2) NOT NULL CHECK (amount > 0),
    method   text          NOT NULL,
    status   text          NOT NULL CHECK (status IN ('captured', 'failed', 'refunded')),
    paid_at  timestamptz   NOT NULL
);

INSERT INTO customers (email, name, country, city, referred_by, created_at) VALUES
    ('maya@example.com',  'Maya Chen',   'US', 'Portland',  NULL, '2026-01-05 10:00+00'),
    ('ravi@example.com',  'Ravi Kumar',  'IN', 'Bengaluru', 1,    '2026-01-19 08:30+00'),
    ('sofia@example.com', 'Sofia Rossi', 'IT', 'Milan',     1,    '2026-02-02 17:45+00'),
    ('tom@example.com',   'Tom Becker',  'DE', NULL,        2,    '2026-02-14 12:00+00'),
    ('aisha@example.com', 'Aisha Bello', 'NG', 'Lagos',     4,    '2026-03-01 09:15+00'),
    ('lucas@example.com', 'Lucas Silva', 'BR', 'Recife',    NULL, '2026-03-08 14:20+00'),
    ('emma@example.com',  'Emma Wilson', 'US', 'Austin',    NULL, '2026-03-22 19:05+00'),
    ('kenji@example.com', 'Kenji Sato',  'JP', 'Osaka',     3,    '2026-04-10 06:40+00');

INSERT INTO products (sku, name, category, price) VALUES
    ('FUR-001', 'Oak side table',      'furniture', 189.00),
    ('TEX-001', 'Linen sofa cover',    'textiles',   79.00),
    ('LIG-001', 'Ceramic lamp',        'lighting',   64.50),
    ('TEX-002', 'Wool rug',            'textiles',  249.00),
    ('FUR-002', 'Walnut bookshelf',    'furniture', 420.00),
    ('GFT-050', 'Gift card',           NULL,         50.00),
    ('DEC-001', 'Brass candle holder', 'decor',      18.00);

INSERT INTO orders (customer_id, status, created_at) VALUES
    (1, 'shipped',   '2026-03-02 11:00+00'),
    (1, 'paid',      '2026-04-11 16:30+00'),
    (2, 'shipped',   '2026-03-15 07:10+00'),
    (3, 'shipped',   '2026-03-20 13:00+00'),
    (3, 'refunded',  '2026-04-02 18:25+00'),
    (4, 'pending',   '2026-04-20 10:00+00'),
    (5, 'paid',      '2026-04-22 15:45+00'),
    (7, 'cancelled', '2026-04-25 20:00+00'),
    (8, 'shipped',   '2026-05-01 03:30+00'),
    (1, 'shipped',   '2026-05-03 12:15+00');

INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES
    (1,  1, 1, 189.00), (1, 3, 2, 64.50),
    (2,  2, 1,  79.00),
    (3,  4, 1, 249.00), (3, 6, 2, 50.00),
    (4,  5, 1, 420.00),
    (5,  3, 1,  59.00),
    (6,  1, 1, 189.00),
    (7,  2, 2,  79.00), (7, 3, 1, 64.50),
    (8,  4, 1, 249.00),
    (9,  6, 1,  50.00),
    (10, 5, 1, 420.00), (10, 1, 1, 189.00);

INSERT INTO payments (order_id, amount, method, status, paid_at) VALUES
    (1,  318.00, 'card',   'captured', '2026-03-02 11:01+00'),
    (2,   79.00, 'paypal', 'captured', '2026-04-11 16:31+00'),
    (3,  349.00, 'card',   'captured', '2026-03-15 07:11+00'),
    (4,  420.00, 'card',   'failed',   '2026-03-20 13:01+00'),
    (4,  420.00, 'card',   'captured', '2026-03-20 13:04+00'),
    (5,   59.00, 'card',   'refunded', '2026-04-02 18:26+00'),
    (7,  222.50, 'card',   'captured', '2026-04-22 15:46+00'),
    (9,   50.00, 'paypal', 'captured', '2026-05-01 03:31+00'),
    (10, 609.00, 'card',   'captured', '2026-05-03 12:16+00');
```

Run it against the `shop` database you created in [Setup](info:setup):

```bash
docker exec -i se-postgres psql -U postgres -d shop < shop.sql
```

```
DROP TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
INSERT 0 8
INSERT 0 7
INSERT 0 10
INSERT 0 14
INSERT 0 9
```

On the first run you'll also see notices that the tables didn't exist yet. Run the script again whenever you want to undo your experiments: it drops the tables and recreates them with the same rows and the same `id` values.

Now open psql in the database, and tell it to print `NULL` visibly (by default it prints nothing, which looks like an empty string):

```bash
docker exec -it se-postgres psql -U postgres -d shop
```

```sql
\pset null '(null)'
```

The output in this chapter uses that setting. Timestamps print with `+00` because the server in the container runs in UTC.

## SELECT and FROM

The simplest query reads columns from a table:

```sql
SELECT name, country, city FROM customers;
```

```
    name     | country |   city
-------------+---------+-----------
 Maya Chen   | US      | Portland
 Ravi Kumar  | IN      | Bengaluru
 Sofia Rossi | IT      | Milan
 Tom Becker  | DE      | (null)
 Aisha Bello | NG      | Lagos
 Lucas Silva | BR      | Recife
 Emma Wilson | US      | Austin
 Kenji Sato  | JP      | Osaka
(8 rows)
```

`SELECT` lists the columns you want, `FROM` names the table. `SELECT *` returns all columns, which is handy for exploring in psql. In application code, list the columns: the query keeps working when someone adds a column, and you don't fetch data you don't use.

SQL keywords aren't case-sensitive (`select` works too), but writing them in capitals makes queries easier to scan. Statements end with a semicolon.

```warn header="Without ORDER BY, row order is not guaranteed"
The rows above came back in insertion order, but that's an accident of how the data is stored right now. After updates, deletes, or with a different query plan, the order can change. If the order matters, say so with `ORDER BY`.
```

## WHERE filters rows

`WHERE` keeps only the rows for which a condition is true:

```sql
SELECT name, price FROM products WHERE price < 100;
```

```
        name         | price
---------------------+-------
 Linen sofa cover    | 79.00
 Ceramic lamp        | 64.50
 Gift card           | 50.00
 Brass candle holder | 18.00
(4 rows)
```

Conditions combine with `AND`, `OR`, and `NOT`. Text values go in single quotes:

```sql
SELECT name, category, price FROM products WHERE category = 'textiles' AND price < 100;
```

```
       name       | category | price
------------------+----------+-------
 Linen sofa cover | textiles | 79.00
(1 row)
```

The comparison operators are `=`, `<>` (not equal; `!=` also works), `<`, `<=`, `>`, `>=`. A few more are used constantly:

- `IN (...)` matches any value in a list: `category IN ('furniture', 'lighting')`.
- `BETWEEN a AND b` is inclusive on both ends: `price BETWEEN 50 AND 100`.
- `LIKE` matches a pattern, where `%` means "any characters" and `_` means "one character". `ILIKE` is PostgreSQL's case-insensitive version.

```sql
SELECT name, email FROM customers WHERE name LIKE 'S%' OR email ILIKE '%KENJI%';
```

```
    name     |       email
-------------+-------------------
 Sofia Rossi | sofia@example.com
 Kenji Sato  | kenji@example.com
(2 rows)
```

When you mix `AND` and `OR`, `AND` binds tighter, just as `&&` does in Java. Use parentheses whenever you mix them; they cost nothing and prevent a whole class of bugs.

For time ranges, use a half-open range: greater than or equal to the start, strictly less than the end. It works for any precision of timestamp and never counts a boundary twice:

```sql
SELECT id, status, created_at
FROM orders
WHERE created_at >= '2026-04-01' AND created_at < '2026-05-01'
ORDER BY created_at;
```

```
 id |  status   |       created_at
----+-----------+------------------------
  5 | refunded  | 2026-04-02 18:25:00+00
  2 | paid      | 2026-04-11 16:30:00+00
  6 | pending   | 2026-04-20 10:00:00+00
  7 | paid      | 2026-04-22 15:45:00+00
  8 | cancelled | 2026-04-25 20:00:00+00
(5 rows)
```

## NULL means "unknown"

Tom Becker has no city. The column holds `NULL`, which in SQL doesn't mean zero or empty: it means **unknown**. That changes how comparisons work. Try to find customers without a city the obvious way:

```sql
SELECT name, city FROM customers WHERE city = NULL;
```

```
 name | city
------+------
(0 rows)
```

Nothing. Is an unknown city equal to an unknown value? SQL's answer is "unknown". Any comparison with `NULL` gives `NULL`, not `true` or `false`:

```sql
SELECT NULL = NULL AS a, NULL <> 1 AS b, 1 = 1 AS c;
```

```
   a    |   b    | c
--------+--------+---
 (null) | (null) | t
(1 row)
```

`WHERE` keeps a row only when the condition is `true`, so rows where it's `NULL` are dropped. To test for `NULL`, use `IS NULL` or `IS NOT NULL`:

```sql
SELECT name, city FROM customers WHERE city IS NULL;
```

```
    name    |  city
------------+--------
 Tom Becker | (null)
(1 row)
```

The trap is that `NULL` also silently disappears from conditions that have nothing to do with it. "Everyone not in Portland":

```sql
SELECT name, city FROM customers WHERE city <> 'Portland';
```

```
    name     |   city
-------------+-----------
 Ravi Kumar  | Bengaluru
 Sofia Rossi | Milan
 Aisha Bello | Lagos
 Lucas Silva | Recife
 Emma Wilson | Austin
 Kenji Sato  | Osaka
(6 rows)
```

Tom isn't in Portland as far as we know, but he's missing: `NULL <> 'Portland'` is `NULL`, so the row is dropped. If you mean "not known to be in Portland", say so: `city <> 'Portland' OR city IS NULL`, or more compactly `city IS DISTINCT FROM 'Portland'`, which treats `NULL` as an ordinary value that's different from every other value.

```warn header="Every condition on a nullable column is a NULL question"
Whenever a column can be `NULL`, ask what you want to happen to those rows, and write it explicitly. This one rule prevents a surprising share of wrong reports and wrong totals. It comes back in [joins](info:joins), [aggregation](info:aggregation), and [subqueries](info:subqueries-ctes).
```

`COALESCE` returns its first non-`NULL` argument, which is the usual way to give a default:

```sql
SELECT name, COALESCE(city, 'unknown') AS city FROM customers WHERE country IN ('DE', 'US');
```

```
    name     |   city
-------------+----------
 Maya Chen   | Portland
 Tom Becker  | unknown
 Emma Wilson | Austin
(3 rows)
```

## Expressions and aliases

The `SELECT` list can compute values, not only copy columns. `AS` names the result:

```sql
SELECT order_id, product_id, quantity, unit_price,
       quantity * unit_price AS line_total
FROM order_items
WHERE order_id IN (1, 3);
```

```
 order_id | product_id | quantity | unit_price | line_total
----------+------------+----------+------------+------------
        1 |          1 |        1 |     189.00 |     189.00
        1 |          3 |        2 |      64.50 |     129.00
        3 |          4 |        1 |     249.00 |     249.00
        3 |          6 |        2 |      50.00 |     100.00
(4 rows)
```

Prices use the `numeric` type, which is exact decimal arithmetic, so `2 * 64.50` is exactly `129.00`. [Schema design](info:schema-design) explains why money should never be a floating-point type.

PostgreSQL has hundreds of functions: `upper(name)`, `lower(email)`, `length(sku)`, `round(price, 0)`, `now()`, `date_trunc('month', created_at)`, and `||` to join strings. You'll meet the useful ones as we go.

## DISTINCT removes duplicates

```sql
SELECT DISTINCT country FROM customers ORDER BY country;
```

```
 country
---------
 BR
 DE
 IN
 IT
 JP
 NG
 US
(7 rows)
```

Two customers are in the US, but `US` appears once. `DISTINCT` applies to the whole row, so `SELECT DISTINCT country, city` returns each distinct pair.

## ORDER BY sorts

`ORDER BY` sorts by one or more columns, ascending by default. `DESC` reverses a column:

```sql
SELECT name, category, price
FROM products
WHERE category IN ('furniture', 'lighting')
ORDER BY price DESC;
```

```
       name       | category  | price
------------------+-----------+--------
 Walnut bookshelf | furniture | 420.00
 Oak side table   | furniture | 189.00
 Ceramic lamp     | lighting  |  64.50
(3 rows)
```

With several columns, later ones break ties in earlier ones. Where do `NULL`s go? In PostgreSQL, `NULL` sorts as larger than any value: last in ascending order, first in descending. Override it with `NULLS FIRST` or `NULLS LAST`:

```sql
SELECT name, category FROM products ORDER BY category NULLS FIRST, name LIMIT 3;
```

```
        name         | category
---------------------+-----------
 Gift card           | (null)
 Brass candle holder | decor
 Oak side table      | furniture
(3 rows)
```

## LIMIT and OFFSET

`LIMIT n` returns at most `n` rows; `OFFSET m` skips the first `m`. Together they page through results:

```sql
SELECT id, customer_id, status, created_at FROM orders ORDER BY created_at DESC LIMIT 3;
```

```
 id | customer_id |  status   |       created_at
----+-------------+-----------+------------------------
 10 |           1 | shipped   | 2026-05-03 12:15:00+00
  9 |           8 | shipped   | 2026-05-01 03:30:00+00
  8 |           7 | cancelled | 2026-04-25 20:00:00+00
(3 rows)
```

```sql
SELECT id, customer_id, status, created_at FROM orders ORDER BY created_at DESC LIMIT 3 OFFSET 3;
```

```
 id | customer_id | status  |       created_at
----+-------------+---------+------------------------
  7 |           5 | paid    | 2026-04-22 15:45:00+00
  6 |           4 | pending | 2026-04-20 10:00:00+00
  2 |           1 | paid    | 2026-04-11 16:30:00+00
(3 rows)
```

```warn header="LIMIT without a unique ORDER BY is random"
If two rows tie on the `ORDER BY` columns, the database may return them in either order, and a different order on the next page. Rows can then appear on two pages or on none. Always end the `ORDER BY` with something unique, such as the primary key: `ORDER BY created_at DESC, id DESC`.
```

`OFFSET` still reads and throws away all the skipped rows, so page 1,000 is slow. [Pagination](https://balaji1202.github.io/java.info/pagination.html) in java.info covers keyset pagination, which avoids that.

## The order a query runs in

You write `SELECT ... FROM ... WHERE ... ORDER BY ... LIMIT`, but the database evaluates the clauses in a different, logical order:

1. `FROM`: pick the table (and, later, join tables).
2. `WHERE`: filter rows.
3. `SELECT`: compute the output columns.
4. `DISTINCT`: remove duplicate rows.
5. `ORDER BY`: sort.
6. `LIMIT` / `OFFSET`: cut.

This explains a common error. An alias defined in `SELECT` doesn't exist yet when `WHERE` runs:

```sql
SELECT order_id, quantity * unit_price AS line_total FROM order_items WHERE line_total > 200;
```

```
ERROR:  column "line_total" does not exist
LINE 1: ...* unit_price AS line_total FROM order_items WHERE line_total...
                                                             ^
```

Repeat the expression in `WHERE` (`WHERE quantity * unit_price > 200`). `ORDER BY` runs after `SELECT`, so it *can* use the alias. The list grows in later articles with `GROUP BY`, `HAVING`, and window functions, but the idea stays: each clause sees only what earlier clauses produced.

This is the logical order, the meaning of the query. The physical plan the database chooses can be very different, as you'll see in [Query plans](info:query-plans).

## Changing rows

Four statements change data. You've already seen `INSERT` in the script. `RETURNING` makes any of them report the rows they touched, which is how you get the generated `id` of a new row:

```sql
INSERT INTO products (sku, name, category, price)
VALUES ('DEC-003', 'Linen napkins', 'textiles', 24.00)
RETURNING id, sku;
```

```
 id |   sku
----+---------
  8 | DEC-003
(1 row)

INSERT 0 1
```

`UPDATE` changes columns in the rows that match `WHERE`, and `DELETE` removes them:

```sql
UPDATE products SET price = 69.00 WHERE sku = 'LIG-001';
```

```
UPDATE 1
```

```sql
DELETE FROM payments WHERE status = 'failed' RETURNING id, order_id, amount;
```

```
 id | order_id | amount
----+----------+--------
  4 |        4 | 420.00
(1 row)

DELETE 1
```

The number after `UPDATE` or `DELETE` is how many rows were affected. Check it: `UPDATE 0` when you expected 1 means your `WHERE` matched nothing.

```warn header="UPDATE and DELETE without WHERE change every row"
`DELETE FROM payments;` deletes every payment, and psql doesn't ask for confirmation. Before running an `UPDATE` or `DELETE` by hand, run a `SELECT` with the same `WHERE` and check the rows. When experimenting, wrap changes in a transaction: type `BEGIN;` first, check the result, then `COMMIT;` to keep it or `ROLLBACK;` to undo it. [Transactions](https://balaji1202.github.io/java.info/transactions.html) explains what that guarantees.
```

Run `shop.sql` again now to undo these changes before you continue.

## Summary

- `SELECT columns FROM table WHERE condition ORDER BY columns LIMIT n` covers most everyday reads.
- `NULL` means unknown: comparisons with it give `NULL`, and `WHERE` drops those rows. Test with `IS NULL`, `IS DISTINCT FROM`, and give defaults with `COALESCE`.
- Use half-open ranges (`>=` start and `<` end) for times, and parentheses when mixing `AND` and `OR`.
- Row order is only guaranteed with `ORDER BY`; end it with a unique column when you paginate.
- Clauses run logically as `FROM`, `WHERE`, `SELECT`, `ORDER BY`, `LIMIT`, so a `SELECT` alias can't be used in `WHERE`.
- `INSERT`, `UPDATE`, and `DELETE` change rows; `RETURNING` shows what changed. Check the affected-row count, and never run `UPDATE` or `DELETE` without `WHERE` unless you mean it.
