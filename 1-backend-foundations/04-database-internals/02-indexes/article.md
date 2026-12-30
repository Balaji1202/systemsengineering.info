# Indexes

Finding order 42 in a `List<Order>` means looking at items one by one, and it gets slower as the list grows. Finding it in a `Map<Long, Order>` jumps straight to the answer. A table without an index is the list. An index is the map.

[Indexes and query performance](https://balaji1202.github.io/java.info/indexes.html) on java.info covers the everyday rules: index foreign keys and filter columns, mind column order, use `EXPLAIN ANALYZE`. Here we go a level lower: what a B-tree looks like on disk, why the column-order rule exists, what an index costs on every write, and the index types beyond the plain one. We measure everything on a table big enough to feel.

## Five million orders

In the `internals` database from [How Postgres stores data](info:postgres-storage), create a bigger cousin of the `shop` database's `orders` table. Amounts are in cents:

```sql
CREATE TABLE orders (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id int         NOT NULL,
    status      text        NOT NULL,
    total_cents bigint      NOT NULL,
    created_at  timestamptz NOT NULL
);

SELECT setseed(0.42);           -- same "random" data on every machine
INSERT INTO orders (customer_id, status, total_cents, created_at)
SELECT 1 + (random() * 99999)::int,
       CASE WHEN r < 0.60 THEN 'shipped'
            WHEN r < 0.95 THEN 'paid'
            WHEN r < 0.98 THEN 'cancelled'
            ELSE 'pending' END,
       100 + (random() * 50000)::int,
       timestamptz '2026-12-30' - random() * interval '365 days'
FROM (SELECT random() AS r FROM generate_series(1, 5000000)) s;
VACUUM ANALYZE orders;

SELECT pg_size_pretty(pg_relation_size('orders'));   -- 326 MB
```

That's 100,000 customers with about 50 orders each, 60% shipped and 2% pending. The insert takes a few seconds. `VACUUM ANALYZE` cleans up and collects the statistics the planner uses; [Query plans](info:query-plans) explains those.

## Without an index

Find one customer's orders:

```sql
EXPLAIN (ANALYZE) SELECT * FROM orders WHERE customer_id = 4242;
```

```
 Gather  (cost=1000.00..68713.78 rows=52 width=35) (actual time=0.635..40.146 rows=53.00 loops=1)
   Workers Planned: 2
   Workers Launched: 2
   ->  Parallel Seq Scan on orders  (cost=0.00..67708.58 rows=22 width=35) (actual time=1.977..37.738 rows=17.67 loops=3)
         Filter: (customer_id = 4242)
         Rows Removed by Filter: 1666649
 Execution Time: 40.170 ms
```

(Postgres 18 also prints `Buffers:` and `Planning` lines with every `ANALYZE`; they're left out here until we need them.) `Seq Scan` means "read the whole table". `Parallel` and `Gather` mean three processes split it and combine their results (the `rows` and `Rows Removed` numbers are per process). Between them they examined five million rows to return 53. On a laptop, a typical run takes about 40 ms, and that's with the whole table cached in memory. Every customer page load would pay it.

## With an index

```sql
CREATE INDEX orders_customer_idx ON orders (customer_id);         -- about 0.7 s
SELECT pg_size_pretty(pg_relation_size('orders_customer_idx'));   -- 34 MB

EXPLAIN (ANALYZE, BUFFERS) SELECT * FROM orders WHERE customer_id = 4242;
```

```
 Bitmap Heap Scan on orders  (cost=4.84..207.97 rows=52 width=35) (actual time=0.050..0.192 rows=53.00 loops=1)
   Recheck Cond: (customer_id = 4242)
   Heap Blocks: exact=53
   Buffers: shared hit=19 read=37
   ->  Bitmap Index Scan on orders_customer_idx  (cost=0.00..4.82 rows=52 width=0) (actual time=0.008..0.008 rows=53.00 loops=1)
         Index Cond: (customer_id = 4242)
         Index Searches: 1
         Buffers: shared read=3
 Execution Time: 0.201 ms
```

**0.2 ms instead of 40 ms**, about 200 times faster, and the gap grows with the table. `BUFFERS` shows the reason: the index lookup read **3 pages**, and fetching the rows read one page per row, 53 pages (`Heap Blocks: exact=53`), because each order of this customer sits on a different page. Instead of 41,000 pages, about 56.

## How a B-tree works

The default index type is a **B-tree**: a balanced tree of 8 KB pages, sorted by the indexed value. Think of binary search, organized in pages instead of single items.

![A B-tree: root, internal and leaf pages](indexes-btree.svg)

- **Leaf pages** hold the entries: the indexed value and the ctid (page and slot) of the row, sorted by value. Each leaf links to the next, so walking a range in order is cheap.
- **Internal pages** hold separator values and pointers to the pages below.
- The **root** is the single page at the top.

A page holds hundreds of entries, so the tree is very shallow. `pageinspect` tells you the height:

```sql
SELECT level FROM bt_metap('orders_customer_idx');
```

```
 level
-------
     2
```

The root sits at level 2 and leaves at level 0: three levels for five million entries. That's the three pages in the plan above. A thousand times more rows would add about one level. This is why an index lookup costs nearly the same on a small table and a huge one.

The tree is sorted, so the same index serves more than equality: ranges (`BETWEEN`, `<`, `>`), `ORDER BY customer_id`, `min()` and `max()`, and prefix matches like `LIKE 'abc%'` (on text columns with the right operator class or the `C` collation).

## Composite indexes and the leading column

An index can cover several columns. Its entries are sorted by the first column, then by the second within each value of the first, like a phone book sorted by last name, then first name:

```sql
CREATE INDEX orders_customer_created_idx ON orders (customer_id, created_at);
DROP INDEX orders_customer_idx;
```

This one index serves three different queries. (From here on, plans are trimmed to the lines that matter.) One customer's orders:

```sql
EXPLAIN (ANALYZE) SELECT * FROM orders WHERE customer_id = 4242;
-- Bitmap Index Scan on orders_customer_created_idx ... Execution Time: 0.069 ms
```

One customer's recent orders, where both columns narrow the range:

```sql
EXPLAIN (ANALYZE) SELECT * FROM orders
WHERE customer_id = 4242 AND created_at > timestamptz '2026-12-01';
```

```
 Index Scan using orders_customer_created_idx on orders  (actual time=0.002..0.003 rows=4.00 loops=1)
   Index Cond: ((customer_id = 4242) AND (created_at > '2026-12-01 00:00:00+00'::timestamp with time zone))
 Execution Time: 0.006 ms
```

And a customer's latest orders, which needs no sort at all because the entries for one customer are already in `created_at` order:

```sql
EXPLAIN (ANALYZE) SELECT * FROM orders WHERE customer_id = 4242 ORDER BY created_at DESC LIMIT 5;
```

```
 Limit  (actual time=0.002..0.003 rows=5.00 loops=1)
   ->  Index Scan Backward using orders_customer_created_idx on orders  (actual time=0.002..0.003 rows=5.00 loops=1)
         Index Cond: (customer_id = 4242)
```

It walks the leaves backward and stops after five rows. But a query on the **second** column alone gets no help:

```sql
EXPLAIN (ANALYZE) SELECT * FROM orders WHERE created_at > timestamptz '2026-12-29';
-- Parallel Seq Scan on orders ... Rows Removed by Filter: 1662135 ... Execution Time: 50.164 ms
```

Orders from the last day are spread across every customer's section of the index, so there is no contiguous range to read. The rule: **put the columns you compare with `=` first, and the range or sort column last.**

```smart header="Skip scan in Postgres 18"
Postgres 18 can sometimes use a composite index without its leading column. If the leading column has only a few distinct values, it runs one small search per value: a **skip scan**. With an index on `(status, created_at)`, the query above becomes a `Bitmap Index Scan` reporting `Index Searches: 5`, a handful of small searches, roughly one per status, instead of a sequential scan. With 100,000 distinct customers in front, skipping isn't worth it, and the planner doesn't. Don't design for skip scan; it's a pleasant fallback.
```

## Indexes cost writes

Every `INSERT`, every `UPDATE` that can't be done as a HOT update, and every `DELETE` (eventually, via VACUUM) has to change every index on the table. Measure it: two empty copies of `orders`, one with only a primary key and one with four extra indexes, then insert the same 500,000 rows into each:

```sql
\timing on
CREATE TABLE orders_bare    (LIKE orders INCLUDING DEFAULTS);
CREATE TABLE orders_indexed (LIKE orders INCLUDING DEFAULTS);
ALTER TABLE orders_bare    ADD PRIMARY KEY (id);
ALTER TABLE orders_indexed ADD PRIMARY KEY (id);
CREATE INDEX ON orders_indexed (customer_id);
CREATE INDEX ON orders_indexed (status);
CREATE INDEX ON orders_indexed (created_at);
CREATE INDEX ON orders_indexed (customer_id, created_at);

INSERT INTO orders_bare    SELECT * FROM orders WHERE id <= 500000;   -- Time: 476 ms
INSERT INTO orders_indexed SELECT * FROM orders WHERE id <= 500000;   -- Time: 3268 ms
```

About **seven times slower** in a typical run, plus the disk space, the extra WAL, and the extra memory the indexes compete for. The question is never "should this column have an index?" but "which queries justify the write cost?"

```warn header="Building an index on a busy table"
`CREATE INDEX` blocks every `INSERT`, `UPDATE` and `DELETE` on the table until it finishes, which on a big table can be minutes. In production use `CREATE INDEX CONCURRENTLY`: it takes longer and can't run inside a transaction, but writes continue meanwhile. If it fails, it leaves an `INVALID` index behind; drop it and try again.
```

## When an index doesn't help

An index pays off when it narrows the result to a small part of the table. Count the shipped orders, 60% of the table, with and without an index on `status`:

```sql
EXPLAIN (ANALYZE) SELECT count(*) FROM orders WHERE status = 'shipped';
-- Parallel Seq Scan ... Execution Time: 135.828 ms

CREATE INDEX orders_status_idx ON orders (status);
EXPLAIN (ANALYZE) SELECT count(*) FROM orders WHERE status = 'shipped';
-- Parallel Index Only Scan using orders_status_idx ... Execution Time: 101.410 ms
```

The index makes it only a little faster: three million matching entries are still three million entries. For conditions that match a large share of rows, Postgres often prefers a sequential scan, and it's right to. An index is for **selective** conditions.

## Partial indexes

Pending orders are rare (2%) but the checkout team queries them constantly: "oldest pending orders first". With the plain `status` index, Postgres finds the 100,000 pending orders, fetches them, and sorts them:

```sql
EXPLAIN (ANALYZE) SELECT * FROM orders WHERE status = 'pending' ORDER BY created_at LIMIT 20;
-- ... Sort ... Parallel Bitmap Heap Scan ... Execution Time: 75.826 ms
```

A **partial index** indexes only the rows that match a `WHERE` clause:

```sql
DROP INDEX orders_status_idx;
CREATE INDEX orders_pending_idx ON orders (created_at) WHERE status = 'pending';
SELECT pg_size_pretty(pg_relation_size('orders_pending_idx'));    -- 2200 kB

EXPLAIN (ANALYZE) SELECT * FROM orders WHERE status = 'pending' ORDER BY created_at LIMIT 20;
```

```
 Limit  (actual time=0.017..0.092 rows=20.00 loops=1)
   ->  Index Scan using orders_pending_idx on orders  (actual time=0.016..0.090 rows=20.00 loops=1)
 Execution Time: 0.098 ms
```

A 2 MB index, already sorted by `created_at`, read for 20 entries. Writes to non-pending orders don't touch it at all. Partial indexes suit "the few rows we care about": unprocessed jobs, active sessions, non-deleted rows.

## Expression indexes

A function applied to a column hides it from a plain index. Add 100,000 customers with mixed-case emails:

```sql
CREATE TABLE customers (
    id      int  PRIMARY KEY,
    name    text NOT NULL,
    email   text NOT NULL,
    country text NOT NULL
);
INSERT INTO customers
SELECT g, 'Customer ' || g, 'Customer' || g || '@Example.com',
       (ARRAY['IN', 'US', 'DE', 'BR'])[1 + g % 4]
FROM generate_series(1, 100000) g;
CREATE INDEX customers_email_idx ON customers (email);
VACUUM ANALYZE customers;

EXPLAIN (ANALYZE) SELECT id FROM customers WHERE lower(email) = 'customer4242@example.com';
-- Seq Scan on customers ... Filter: (lower(email) = ...) ... Execution Time: 27.470 ms
```

The index is sorted by `email`, not by `lower(email)`. Index the expression itself:

```sql
CREATE INDEX customers_email_lower_idx ON customers (lower(email));
ANALYZE customers;
EXPLAIN (ANALYZE) SELECT id FROM customers WHERE lower(email) = 'customer4242@example.com';
-- Index Scan using customers_email_lower_idx ... Execution Time: 0.032 ms
```

The query must use exactly the indexed expression. A unique expression index, `CREATE UNIQUE INDEX ON customers (lower(email))`, also stops two sign-ups that differ only in case.

## Covering indexes and index-only scans

When every column a query needs is in the index, Postgres can answer from the index without visiting the table: an **index-only scan**. The order-history page needs only dates and totals:

```sql
CREATE INDEX orders_customer_covering_idx ON orders (customer_id, created_at) INCLUDE (total_cents);
VACUUM orders;
EXPLAIN (ANALYZE) SELECT customer_id, created_at, total_cents FROM orders WHERE customer_id = 4242;
```

```
 Index Only Scan using orders_customer_covering_idx on orders  (actual time=0.034..0.041 rows=53.00 loops=1)
   Index Cond: (customer_id = 4242)
   Heap Fetches: 0
   Buffers: shared hit=21 read=3
 Execution Time: 0.052 ms
```

`INCLUDE` stores `total_cents` in the leaf entries without making it part of the sort order. Instead of 57 pages (4 index + 53 table) the query read 24. `Heap Fetches: 0` depends on the **visibility map**, a per-page "all rows here are visible to everyone" flag that VACUUM maintains; on a page that changed since the last VACUUM, Postgres must still check the table. That's why we ran `VACUUM` first.

## Other index types

A B-tree handles values that sort. Other data needs other structures:

| Type | Good for |
|---|---|
| **GIN** | "contains" queries: words in a document ([full-text search](info:full-text-search)), keys in `jsonb`, elements of arrays, trigrams for `LIKE '%x%'` |
| **GiST** | geometric and range data: overlapping time ranges, nearest points |
| **BRIN** | huge tables whose physical order follows a column, like append-only event logs by time; tiny, stores only min/max per block range |
| **HNSW, IVFFlat** (pgvector) | nearest-neighbor search over embeddings ([vector indexes](info:vector-indexes)) |

And there's an entirely different family of storage engines, **LSM-trees**, that never update pages in place; [Storage engines](info:storage-engines) compares them with B-trees.

## Finding unused indexes

Postgres counts how often each index is used:

```sql
SELECT indexrelname, idx_scan, pg_size_pretty(pg_relation_size(indexrelid)) AS size
FROM pg_stat_user_indexes
WHERE relname = 'orders'
ORDER BY idx_scan;
```

An index with `idx_scan = 0` after weeks of production traffic costs you on every write and helps no reads. Check replicas too (the counters are per server), and keep indexes that back `UNIQUE` or primary-key constraints, since those enforce correctness even if no query reads them.

## Summary

- A B-tree is a shallow, sorted tree of pages. A lookup reads one page per level, three or four for millions of rows, then one page per matching row.
- Composite indexes are sorted by the first column, then the next: equality columns first, the range or sort column last. A query on a later column alone usually can't use it.
- Every index slows inserts, non-HOT updates, and deletes; four extra indexes made bulk inserts about seven times slower here. Build them in production with `CREATE INDEX CONCURRENTLY`.
- Indexes help selective conditions. For conditions matching a large share of rows a sequential scan is often faster.
- Partial indexes cover only the rows you query, expression indexes cover `lower(email)`-style lookups, and `INCLUDE` columns allow index-only scans.
- GIN, GiST, BRIN, and pgvector's indexes handle data that doesn't sort. Drop indexes that `pg_stat_user_indexes` shows are never used.
