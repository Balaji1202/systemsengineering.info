# Query plans

When a query is slow, don't guess. `EXPLAIN ANALYZE` shows you where the time went: it shows every step Postgres took, how long each one took, how many rows it produced, and how many times it ran. It turns "the query is slow" into "this one step is the problem".

You've already used it in [Indexes](info:indexes) to see a sequential scan turn into an index scan. This article teaches you to read any plan: the parts of a node, the join methods, where estimates come from, and how a wrong estimate leads to a slow plan. We keep using the `internals` database with its five-million-row `orders` table and 100,000 `customers`. The plans below assume the `(customer_id, created_at)` index from Indexes but not the covering one, so drop that first, or Postgres will pick it and your plans will differ:

```sql
DROP INDEX IF EXISTS orders_customer_covering_idx;
```

## Two kinds of EXPLAIN

- `EXPLAIN SELECT ...` shows the plan Postgres **intends** to use, with its **estimates**. It doesn't run the query.
- `EXPLAIN (ANALYZE, BUFFERS) SELECT ...` **runs** the query and shows what actually happened next to the estimates, plus how many pages each step touched.

```warn header="ANALYZE really runs the statement"
`EXPLAIN ANALYZE UPDATE ...` really updates the rows, and `EXPLAIN ANALYZE DELETE ...` really deletes them. Wrap such statements in a transaction and roll it back: `BEGIN; EXPLAIN (ANALYZE) UPDATE ...; ROLLBACK;`.
```

## Reading one node

A plan is a tree. Each line starting with `->` is a node; its children are indented below it. Execution starts at the innermost nodes, and rows flow upward. Here is one node from the previous article:

```
Bitmap Heap Scan on orders  (cost=4.84..207.97 rows=52 width=35) (actual time=0.050..0.192 rows=53.00 loops=1)
```

- `cost=4.84..207.97`: the planner's estimate of the work, in abstract units, before the first row and for all rows. Costs are only for comparing alternative plans; they are not milliseconds.
- `rows=52`: the **estimated** number of rows this node returns.
- `width=35`: the estimated average row size in bytes.
- `actual time=0.050..0.192`: real milliseconds until the first row and until the last row, **per loop**.
- `rows=53.00`: the **actual** number of rows, averaged per loop (Postgres 18 shows decimals because of that averaging).
- `loops=1`: how many times this node ran.

With `BUFFERS`, each node also says how many pages it found in shared buffers (`shared hit`) and how many it had to request from the operating system (`shared read`). Postgres can't tell whether a "read" came from the OS cache or the disk, but a run with many reads is a cold run. Run a query twice before you trust its time.

## Scans

**How a table is read:**

- **Seq Scan**: every page, in order. Best for small tables and for conditions that match much of the table.
- **Index Scan**: walk the index, fetch each matching row from the table. Best for a few rows, or when the index order gives the `ORDER BY` for free.
- **Index Only Scan**: answer from the index alone (see [covering indexes](info:indexes)).
- **Bitmap Index Scan + Bitmap Heap Scan**: collect all matching row locations from one or more indexes first, sort them by page, then read each table page once. Best in the middle: too many rows for an index scan, too few for a sequential scan. Two bitmaps can be combined with `BitmapAnd`/`BitmapOr` to use two indexes at once.

Each `Parallel` variant splits the work among worker processes, and a `Gather` or `Gather Merge` node above combines their output.

## Joins

**How two inputs are combined:**

- **Nested Loop**: for each row of the outer input, look up matching rows in the inner input. Excellent when the outer side is small and the inner side has an index.
- **Hash Join**: read the smaller input into an in-memory hash table keyed by the join column, then stream the larger input and probe it. Good for joining large sets on equality.
- **Merge Join**: walk two inputs that are both sorted by the join key side by side. Good when both are already sorted, for example by an index.

Three real plans show them at work.

### One customer: a nested loop

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT c.name, count(*)
FROM orders o JOIN customers c ON c.id = o.customer_id
WHERE c.id = 4242
GROUP BY c.name;
```

```
 HashAggregate  (actual time=0.059..0.059 rows=1.00 loops=1)
   Group Key: c.name
   Buffers: shared hit=28
   ->  Nested Loop  (actual time=0.039..0.049 rows=53.00 loops=1)
         ->  Index Scan using customers_pkey on customers c  (actual time=0.014..0.014 rows=1.00 loops=1)
               Index Cond: (id = 4242)
         ->  Index Only Scan using orders_customer_created_idx on orders o  (actual time=0.024..0.031 rows=53.00 loops=1)
               Index Cond: (customer_id = 4242)
 Execution Time: 0.119 ms
```

Read it from the inside: one customer through the primary key, then that customer's 53 orders through the `(customer_id, created_at)` index (index-only, because the query needs nothing else from `orders`), then a count. 28 pages, 0.1 ms. (We trim plans to the useful lines from here on.)

### Every order by country: a hash join over five million rows

```sql
EXPLAIN (ANALYZE)
SELECT c.country, count(*), sum(o.total_cents)
FROM orders o JOIN customers c ON c.id = o.customer_id
GROUP BY c.country;
```

```
 Finalize GroupAggregate  (actual time=579.741..580.578 rows=4.00 loops=1)
   ->  Gather Merge  (actual time=579.711..580.548 rows=12.00 loops=1)
         Workers Launched: 2
         ->  Sort  (actual time=576.852..576.854 rows=4.00 loops=3)
               ->  Partial HashAggregate  (actual time=576.835..576.838 rows=4.00 loops=3)
                     ->  Hash Join  (actual time=11.737..413.720 rows=1666666.67 loops=3)
                           Hash Cond: (o.customer_id = c.id)
                           ->  Parallel Seq Scan on orders o  (actual time=0.065..73.029 rows=1666666.67 loops=3)
                           ->  Hash  (actual time=11.538..11.539 rows=100000.00 loops=3)
                                 Buckets: 131072  Batches: 1  Memory Usage: 4931kB
                                 ->  Seq Scan on customers c  (actual time=0.004..4.725 rows=100000.00 loops=3)
 Execution Time: 580.685 ms
```

Each of the three processes builds a hash table of all 100,000 customers (12 ms), streams its third of the orders through it (about 400 ms), and aggregates; the leader merges the three partial results. Over half a second, and **nothing is wrong with this plan**: joining five million rows is simply a lot of work. You can't index your way out of a query that has to read everything. If a dashboard needs this on every page view, change the design: precompute it on a schedule, maintain a running total, or cache it.

### A range of customers: the plan tells you where the time goes

```sql
EXPLAIN (ANALYZE)
SELECT o.id, c.name
FROM orders o JOIN customers c ON c.id = o.customer_id
WHERE o.customer_id BETWEEN 100 AND 130;
```

```
 Hash Join  (actual time=10.236..11.440 rows=1520.00 loops=1)
   Hash Cond: (o.customer_id = c.id)
   ->  Bitmap Heap Scan on orders o  (actual time=0.229..1.286 rows=1520.00 loops=1)
         Recheck Cond: ((customer_id >= 100) AND (customer_id <= 130))
         ->  Bitmap Index Scan on orders_customer_created_idx  (actual time=0.116..0.116 rows=1520.00 loops=1)
   ->  Hash  (actual time=9.947..9.947 rows=100000.00 loops=1)
         ->  Seq Scan on customers c  (actual time=0.003..4.529 rows=100000.00 loops=1)
 Execution Time: 11.833 ms
```

Finding the 1,520 orders took about 1.3 ms. Then the plan builds a hash table of **all 100,000 customers** (10 ms) to look up 31 of them. Most of the time goes into a step you'd never guess from the SQL.

Postgres doesn't know that `c.id` must also lie between 100 and 130; it only applies the range to `o.customer_id`. Say it explicitly:

```sql
EXPLAIN (ANALYZE)
SELECT o.id, c.name
FROM orders o JOIN customers c ON c.id = o.customer_id
WHERE o.customer_id BETWEEN 100 AND 130 AND c.id BETWEEN 100 AND 130;
```

```
 Nested Loop  (cost=0.72..262.84 rows=1 width=22) (actual time=0.009..0.571 rows=1520.00 loops=1)
   ->  Index Scan using customers_pkey on customers c  (actual time=0.003..0.006 rows=31.00 loops=1)
         Index Cond: ((id >= 100) AND (id <= 130))
   ->  Index Scan using orders_customer_created_idx on orders o  (cost=0.43..8.45 rows=1 width=12) (actual time=0.002..0.015 rows=49.03 loops=31)
         Index Cond: ((customer_id = c.id) AND (customer_id >= 100) AND (customer_id <= 130))
 Execution Time: 0.617 ms
```

Twenty times faster. This plan also shows how to read **loops**: the inner index scan ran 31 times, once per customer, returning on average 49.03 rows in 0.015 ms each time. Its total is 31 × 49 ≈ 1,520 rows and 31 × 0.015 ≈ 0.5 ms. Always multiply by `loops` before deciding a node is cheap.

Look at the estimates too: the planner expected `rows=1` from the join and got 1,520. It treated the two `BETWEEN` conditions as independent filters and multiplied their selectivities, which badly underestimates rows that satisfy both. Here the wrong guess happened to be harmless. The next sections are about when it isn't.

```smart header="Trying another plan"
To see what a different plan would cost, switch a method off for your session: `SET enable_hashjoin = off;`. For the first range query, Postgres then picks a Merge Join that ran in 0.9 ms. Use these settings only for experiments, then `RESET enable_hashjoin;`. They are blunt instruments; in production, fix the cause (statistics, indexes, the query) instead.
```

## Estimates come from statistics

The planner chooses between plans by estimating how many rows each step produces. Those estimates come from statistics that `ANALYZE` collects (autovacuum runs it in the background): per column, the most common values, a histogram, the number of distinct values. They're stored in `pg_stats`.

The single most useful habit with a plan: **compare the estimated `rows=` with the actual `rows=` on each node.** A gap of 10× or more means the planner is guessing, and every decision built on that node (join method, join order, memory) may be wrong.

### Stale statistics

Create a small table, analyze it, then load it up and query before statistics catch up:

```sql
CREATE TABLE shipments (id int, warehouse_id int);
ALTER TABLE shipments SET (autovacuum_enabled = false);   -- so autovacuum doesn't fix it for us
INSERT INTO shipments SELECT g, g % 100 FROM generate_series(1, 100) g;
ANALYZE shipments;
INSERT INTO shipments SELECT g, 7 FROM generate_series(101, 500100) g;

EXPLAIN (ANALYZE) SELECT * FROM shipments WHERE warehouse_id = 7;
```

```
 Seq Scan on shipments  (cost=0.00..4979.25 rows=1 width=8) (actual time=0.006..20.738 rows=500001.00 loops=1)
```

Estimate 1, reality 500,001. After `ANALYZE shipments;` the estimate is `rows=500000`. A planner that believes a step returns one row will happily put it on the outer side of a nested loop and run the inner side half a million times. Autovacuum refreshes statistics eventually, but not instantly: **after a bulk load or a big delete, run `ANALYZE` yourself.**

### Correlated columns

The planner assumes conditions on different columns are independent. Here each city belongs to exactly one country:

```sql
CREATE TABLE addresses (id int, city text, country text);
INSERT INTO addresses
SELECT g, 'city' || (g % 100), 'country' || (g % 100 % 10) FROM generate_series(1, 1000000) g;
ANALYZE addresses;

EXPLAIN (ANALYZE) SELECT * FROM addresses WHERE city = 'city7' AND country = 'country7';
```

```
 Seq Scan on addresses  (cost=0.00..21370.00 rows=951 width=19) (actual time=0.006..24.713 rows=10000.00 loops=1)
```

1% of rows have `city7` and 10% have `country7`, so the planner multiplies: 0.1% of a million, about 1,000. But every `city7` row is in `country7`, so the true answer is 10,000. Tell the planner about the relationship with **extended statistics**:

```sql
CREATE STATISTICS addresses_city_country (dependencies) ON city, country FROM addresses;
ANALYZE addresses;
EXPLAIN (ANALYZE) SELECT * FROM addresses WHERE city = 'city7' AND country = 'country7';
-- Seq Scan on addresses  (cost=0.00..21370.00 rows=10067 width=19) (actual ... rows=10000.00 loops=1)
```

Now the estimate is right. Real data is full of such correlations: city and postcode, product and category, status and date.

## Memory: when a step spills to disk

Sorts, hash tables, and hash aggregates get `work_mem` of memory each (4 MB by default). When they need more, they spill to temporary files:

```sql
EXPLAIN (ANALYZE)
SELECT id, total_cents FROM orders WHERE created_at > '2026-10-01' ORDER BY total_cents DESC;
```

```
 Sort  (actual time=481.986..537.707 rows=1233690.00 loops=1)
   Sort Key: total_cents DESC
   Sort Method: external merge  Disk: 31400kB
```

`external merge  Disk: 31400kB` means the sort didn't fit and went through temporary files. With `SET work_mem = '256MB';` it becomes `Sort Method: quicksort  Memory: 87705kB`. Look for `Disk:` and for `Batches:` greater than 1 on hash nodes. Raise `work_mem` per session or per role for reporting queries rather than globally: it applies to *each* sort or hash in *each* connection, so a global 256 MB with 100 connections running complex queries can exhaust the server's memory.

## A plan that went badly wrong

Estimates and costs are models, and sometimes the model loses badly. Turn off parallel workers, as on a server configured that way, and ask for the ten biggest spenders:

```sql
SET max_parallel_workers_per_gather = 0;
EXPLAIN (ANALYZE)
SELECT customer_id, sum(total_cents) AS spent
FROM orders GROUP BY customer_id ORDER BY spent DESC LIMIT 10;
```

```
 Limit  (actual time=7958.902..7958.903 rows=10.00 loops=1)
   Buffers: shared hit=1936139 read=3082894
   ->  Sort  (actual time=7958.901..7958.902 rows=10.00 loops=1)
         ->  GroupAggregate  (actual time=0.142..7945.833 rows=100000.00 loops=1)
               Group Key: customer_id
               ->  Index Scan using orders_customer_created_idx on orders  (cost=0.43..318684.42 rows=5000000 width=12) (actual time=0.035..7691.842 rows=5000000.00 loops=1)
 Execution Time: 7958.953 ms
```

**Eight seconds.** To get rows grouped by customer without sorting, the planner walks the whole `(customer_id, created_at)` index and fetches each of the five million rows from the table, one at a time, in index order. The rows of one customer are scattered over the table, so that's five million page visits (`hit` + `read` above). The alternative it rejected, a sequential scan into a hash aggregate, looked expensive because 100,000 groups don't fit in 4 MB and would spill. Give the aggregate enough memory:

```sql
SET work_mem = '32MB';
-- same query
```

```
 Limit  (actual time=651.191..651.192 rows=10.00 loops=1)
   ->  Sort  (actual time=651.190..651.190 rows=10.00 loops=1)
         ->  HashAggregate  (actual time=639.858..647.648 rows=100000.00 loops=1)
               Batches: 1  Memory Usage: 16401kB
               ->  Seq Scan on orders  (actual time=0.006..151.906 rows=5000000.00 loops=1)
 Execution Time: 651.381 ms
```

Twelve times faster. (With the default parallel settings, Postgres picked a parallel hash plan at about 0.4 s.) Two lessons: an index can make a plan *worse* when it leads to many scattered row fetches, and the actual times, not the costs, are the truth.

## Finding the queries worth reading

`EXPLAIN` is for one query you already suspect. To find the suspects, rank queries by **total** time, not by the slowest single run: a 5 ms query called ten million times a day costs more than a 5-second report run twice. The `pg_stat_statements` extension collects exactly that, and [The N+1 problem](info:n-plus-one) shows how to spot the many-small-queries pattern an ORM produces. For a single slow query in production, `auto_explain` can log the plans of statements slower than a threshold.

## Summary

- `EXPLAIN` shows estimates; `EXPLAIN (ANALYZE, BUFFERS)` runs the query and shows actual rows, times, and pages per node. Wrap data-changing statements in `BEGIN ... ROLLBACK`.
- Read plans from the innermost node outward. Multiply a node's time and rows by `loops`.
- Scans: sequential, index, index-only, bitmap. Joins: nested loop (small outer side, indexed inner side), hash join (large sets), merge join (sorted inputs).
- Compare estimated and actual rows. Big gaps come from stale statistics (run `ANALYZE` after bulk changes) or correlated columns (`CREATE STATISTICS`).
- `Disk:` and `Batches:` mean a step ran out of `work_mem`. Raise it per session or role, not globally.
- Costs are a model. When a plan is slow, the actual times show where, and sometimes the cure is a hint the planner lacked: a redundant condition, statistics, or memory. Some queries are slow because they do a lot of work; change the design for those.
