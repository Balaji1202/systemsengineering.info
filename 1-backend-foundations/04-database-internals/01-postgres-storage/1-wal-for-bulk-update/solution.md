```sql
SELECT pg_current_wal_lsn() AS before \gset
UPDATE wal_demo SET balance = balance + 1;
SELECT pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), :'before')) AS wal;

CHECKPOINT;
SELECT pg_current_wal_lsn() AS before \gset
UPDATE wal_demo SET balance = balance + 1;
SELECT pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), :'before')) AS wal;

SELECT pg_current_wal_lsn() AS before \gset
UPDATE wal_demo SET balance = balance + 1;
SELECT pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), :'before')) AS wal;

SELECT pg_size_pretty(pg_total_relation_size('wal_demo'));
```

A typical run printed 22 MB, 34 MB and 22 MB of WAL, for a table plus index of about 6.5 MB.

The WAL is bigger than the table because every one of the 100,000 updates is logged as its own record: which page, which slot, the new row version, and bookkeeping for the old version and for the transaction. Small records add up when there are a hundred thousand of them.

The update right after a `CHECKPOINT` is the largest because of **full-page writes**. The first time a page changes after a checkpoint, Postgres logs a complete copy of the 8 KB page, so that recovery can rebuild the page even if a crash left it half-written on disk. Later changes to the same page, until the next checkpoint, log only the difference.

This is why bulk updates on large tables can produce gigabytes of WAL, fill the WAL disk, and slow down [replicas](info:replication) that have to receive and replay all of it. Batch big rewrites and watch WAL volume when you run them.
