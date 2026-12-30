importance: 4

---

# How much WAL does an update write?

In the `internals` database, create a table of 100,000 rows:

```sql
CREATE TABLE wal_demo (id int PRIMARY KEY, balance bigint);
INSERT INTO wal_demo SELECT g, 0 FROM generate_series(1, 100000) g;
```

Measure how many bytes of WAL these produce, using `pg_current_wal_lsn()` and `pg_wal_lsn_diff` as in the article:

1. `UPDATE wal_demo SET balance = balance + 1;`
2. `CHECKPOINT;` followed by the same `UPDATE`.
3. The same `UPDATE` once more, without a checkpoint.

Compare the numbers with the size of the table and its index (`pg_total_relation_size('wal_demo')`). Why is the WAL bigger than the table? Why is the second measurement the largest?
