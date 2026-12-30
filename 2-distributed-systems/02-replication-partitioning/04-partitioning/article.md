# Partitioning

An orders table grows to billions of rows and tens of thousands of writes a second. No single machine can hold it or keep up. **Partitioning** (also called **sharding**) splits a dataset that's too big or too busy for one machine into pieces, and each piece lives in a different place.

Replication puts the *same* data on several machines. Partitioning puts *different* data on different machines. Real systems combine both: each partition is itself replicated.

## Why partition

- **Size:** the data no longer fits on one machine's disk, or its working set no longer fits in memory.
- **Throughput:** one machine can't handle all the reads and writes.
- **Operations:** you can back up, move, or drop one piece without touching the rest.

The goals are to spread data and load **evenly**, and to make most queries touch **one** partition. Partitioning is easy to do and hard to do well. A bad choice concentrates load on a few partitions (**skew**, and the overloaded ones are **hot spots**), and turns ordinary queries into queries against every partition.

## Two ways to pick a partition

**By key range.** Each partition owns a continuous range of the key: customers A to F, G to M, and so on, or one month of events per partition. Neighboring keys live together, so **range queries** are efficient: "all events in February" reads one partition. The risk is hot spots. If the key is a timestamp, every new write goes to the newest partition, while the others sit idle.

**By hash of the key.** Run the key through a hash function and use the result to pick a partition. Keys spread evenly whatever their values, which defuses hot spots from clustered keys like timestamps or sequential ids. The price: **neighboring keys are scattered**, so a range query has to ask every partition.

![Range and hash partitioning of the same events](partitioning-hash-vs-range.svg)

## Trying both in Postgres

Postgres's declarative partitioning splits one table into several inside a single server. It doesn't spread load over machines, but it shows the query behavior exactly. In your `shop` database, create an events table partitioned by hash of `user_id`, and the same table partitioned by month:

```sql
CREATE TABLE ev_h (id bigint, user_id int, created_at timestamptz, payload text) PARTITION BY HASH (user_id);
CREATE TABLE ev_h0 PARTITION OF ev_h FOR VALUES WITH (MODULUS 4, REMAINDER 0);
CREATE TABLE ev_h1 PARTITION OF ev_h FOR VALUES WITH (MODULUS 4, REMAINDER 1);
CREATE TABLE ev_h2 PARTITION OF ev_h FOR VALUES WITH (MODULUS 4, REMAINDER 2);
CREATE TABLE ev_h3 PARTITION OF ev_h FOR VALUES WITH (MODULUS 4, REMAINDER 3);

CREATE TABLE ev_r (id bigint, user_id int, created_at timestamptz, payload text) PARTITION BY RANGE (created_at);
CREATE TABLE ev_r_2026_01 PARTITION OF ev_r FOR VALUES FROM ('2026-01-01') TO ('2026-02-01');
CREATE TABLE ev_r_2026_02 PARTITION OF ev_r FOR VALUES FROM ('2026-02-01') TO ('2026-03-01');
CREATE TABLE ev_r_2026_03 PARTITION OF ev_r FOR VALUES FROM ('2026-03-01') TO ('2026-04-01');
CREATE TABLE ev_r_2026_04 PARTITION OF ev_r FOR VALUES FROM ('2026-04-01') TO ('2026-05-01');

INSERT INTO ev_h
SELECT g, 1 + (random() * 9999)::int, '2026-01-01'::timestamptz + random() * interval '119 days', 'click'
FROM generate_series(1, 400000) g;
INSERT INTO ev_r SELECT * FROM ev_h;

CREATE INDEX ON ev_h (user_id);
CREATE INDEX ON ev_r (user_id);
CREATE INDEX ON ev_r (created_at);
ANALYZE ev_h;
ANALYZE ev_r;
```

An index created on the parent table is created on every partition. Now look at four plans.

**Hash by user, one user:**

```sql
EXPLAIN (COSTS OFF) SELECT * FROM ev_h WHERE user_id = 4242;
```

```
 Bitmap Heap Scan on ev_h0 ev_h
   Recheck Cond: (user_id = 4242)
   ->  Bitmap Index Scan on ev_h0_user_id_idx
         Index Cond: (user_id = 4242)
```

Only `ev_h0` appears. Postgres computed the hash of 4242, knew which partition holds it, and never touched the other three. This is **partition pruning**.

**Hash by user, a range of users:**

```sql
EXPLAIN (COSTS OFF) SELECT count(*) FROM ev_h WHERE user_id BETWEEN 4000 AND 4100;
```

```
 Aggregate
   ->  Append
         ->  Bitmap Heap Scan on ev_h0 ev_h_1
         ...
         ->  Bitmap Heap Scan on ev_h1 ev_h_2
         ...
         ->  Bitmap Heap Scan on ev_h2 ev_h_3
         ...
         ->  Bitmap Heap Scan on ev_h3 ev_h_4
```

All four. Hashing scattered users 4000 to 4100 across every partition, so the query can't prune.

**Range by month, a two-day window:**

```sql
EXPLAIN (COSTS OFF)
SELECT count(*) FROM ev_r WHERE created_at >= '2026-02-10' AND created_at < '2026-02-12';
```

```
 Aggregate
   ->  Bitmap Heap Scan on ev_r_2026_02 ev_r
         ...
```

Only February. Time-window queries prune perfectly on a time-partitioned table.

**Range by month, one user:**

```sql
EXPLAIN (COSTS OFF) SELECT * FROM ev_r WHERE user_id = 4242;
```

```
 Append
   ->  Bitmap Heap Scan on ev_r_2026_01 ev_r_1
   ...
   ->  Bitmap Heap Scan on ev_r_2026_02 ev_r_2
   ...
   ->  Bitmap Heap Scan on ev_r_2026_03 ev_r_3
   ...
   ->  Bitmap Heap Scan on ev_r_2026_04 ev_r_4
```

All four months, because a user's events are spread over all of them. Four index lookups instead of one.

That last plan is the lesson people learn late: **partitioning helps only the queries that include the partition key.** Every other query becomes a **scatter-gather**: ask every partition, then combine the answers. On one Postgres that means a few extra index lookups. Across machines it means a network round trip to every shard, and the query is as slow as the slowest shard ([the tail at scale](info:scalability-percentiles)).

## Choosing the partition key

Ask what your most important queries filter by, and what spreads the load evenly.

| Workload | Reasonable key | Why |
|---|---|---|
| Multi-tenant SaaS | tenant id | A tenant's data stays together; almost every query is per tenant; isolation is simple |
| Logs, metrics, events | time (range) | Queries are time windows; old partitions are dropped cheaply |
| User-centric app | user id (hash) | Per-user operations touch one partition; load is even |
| Per-user queries and time windows | user id (hash), then time inside each | Both kinds of query prune |

```warn header="A key that only increases"
A timestamp or an auto-increment id as a **range** key sends every new write to the last partition. That one partition gets all the write load and the others none. Either hash the key, or put something in front of it (tenant id, user id) so writes spread out.
```

## Hot keys

A good key can still produce a hot partition: one celebrity account, one enormous tenant, one viral product. Hashing spreads *keys*, but it can't split a **single** key: every write for `product:42` goes to the same place. Options:

- **Salt the key:** append a small suffix (`product:42#0` to `product:42#9`) so writes spread over ten partitions. Reads must now query all ten and combine the results, so do this only for keys known to be hot.
- **Isolate the hot tenant** on its own partition or machine.
- **Cache** the hot reads.
- **Detect skew:** monitor load per partition, not just the average across them.

## Partitioning in practice

- **Inside one Postgres,** declarative partitioning organizes a big table: queries prune, indexes stay smaller, and dropping old data is instant (`DETACH PARTITION` and `DROP TABLE`, instead of a huge `DELETE`). It doesn't spread load over machines.
- **Across machines,** use a database that partitions natively (Cassandra, DynamoDB, MongoDB, CockroachDB, YugabyteDB, Vitess for MySQL, Citus for Postgres) or route queries in your application. Application-level sharding works, and every cross-shard feature (joins, unique constraints, transactions, rebalancing) becomes your code.
- **Cross-partition work is the cost.** A transaction or join that spans partitions needs coordination, which is slower and fails in more ways ([sagas](info:sagas) are one answer). Design so that the common operations stay inside one partition. How data is moved when partitions are added is the topic of [consistent hashing](info:consistent-hashing).

```smart header="Don't shard too early"
One well-indexed Postgres server on modern hardware handles tens of thousands of simple queries per second and terabytes of data. Sharding adds permanent complexity to every query and every migration. Partition when measurements say one machine won't be enough soon ([capacity planning](info:capacity-planning)), not because a system might be big one day.
```

## What goes wrong in real systems

- **A partition key that no important query uses,** so every query scatters.
- **A monotonically increasing range key,** with all writes on the last partition.
- **Too few partitions** to spread load, or so many that planning and memory overhead dominate.
- **Cross-shard joins on a hot path.**
- **Sharding before it's needed.**

## Summary

- Partitioning splits data so each piece lives in one place; replication copies each piece for safety. They're combined.
- Range partitioning keeps neighbors together (good range queries, risk of hot spots); hash partitioning spreads keys evenly (no range queries).
- Queries that include the partition key touch one partition (pruning); all others ask every partition (scatter-gather), which is slower, especially across machines.
- Choose the key by your most important queries and by even load. Handle a single hot key with salting, isolation, or caching.
- Keep common operations inside one partition, and don't shard before the numbers require it.
