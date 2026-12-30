```sql
\timing on
CREATE TABLE ev_r2 (LIKE ev_r INCLUDING ALL) PARTITION BY RANGE (created_at);
CREATE TABLE ev_r2_01 PARTITION OF ev_r2 FOR VALUES FROM ('2026-01-01') TO ('2026-02-01');
CREATE TABLE ev_r2_02 PARTITION OF ev_r2 FOR VALUES FROM ('2026-02-01') TO ('2026-03-01');
CREATE TABLE ev_r2_03 PARTITION OF ev_r2 FOR VALUES FROM ('2026-03-01') TO ('2026-04-01');
CREATE TABLE ev_r2_04 PARTITION OF ev_r2 FOR VALUES FROM ('2026-04-01') TO ('2026-05-01');
INSERT INTO ev_r2 SELECT * FROM ev_r;

DELETE FROM ev_r WHERE created_at < '2026-02-01';
ALTER TABLE ev_r2 DETACH PARTITION ev_r2_01;
DROP TABLE ev_r2_01;
```

A typical run:

```
DELETE 104305
Time: 22.233 ms
ALTER TABLE
Time: 3.889 ms
DROP TABLE
Time: 1.634 ms
```

At this size both are quick. But `DELETE` does work for every row: it finds each one, marks it dead, writes WAL for it (which every replica must replay), and leaves 104,305 dead rows that `VACUUM` must clean up later; until then the space isn't reusable and the indexes still point at them. Its cost grows with the number of rows: on a table with a billion rows per month, the same statement runs for hours, generates huge amounts of WAL, and makes replicas lag.

Detaching and dropping a partition is a metadata change plus deleting files. Its cost doesn't depend on how many rows the partition holds. That's one of the main reasons to partition time-series tables by time, even on a single server.
