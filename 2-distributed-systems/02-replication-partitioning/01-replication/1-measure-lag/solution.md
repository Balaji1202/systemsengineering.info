Create a table, start the insert in the background, and sample `pg_stat_replication` in a loop:

```bash
docker exec pg-primary psql -U postgres -c "CREATE TABLE bulk (id bigint, pad text)"

docker exec pg-primary psql -U postgres \
  -c "INSERT INTO bulk SELECT g, repeat('x', 100) FROM generate_series(1, 2000000) g" &

for i in $(seq 1 30); do
  docker exec pg-primary psql -tA -U postgres -c "
    SELECT pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)), replay_lag
    FROM pg_stat_replication"
  sleep 0.1
done
wait
```

A typical run on a laptop (each sample takes a little over 0.1 s because of `docker exec`):

```
0 bytes|00:00:00.002703
30 MB|00:00:00.150283
30 MB|00:00:00.18816
32 MB|00:00:00.097366
16 MB|00:00:00.11097
0 bytes|00:00:00.112314
0 bytes|00:00:00.112314
```

The replica fell about 30 MB of WAL behind while the insert ran (about 2.5 seconds), and caught up within about a second of it finishing. Note that `replay_lag` keeps showing its last measured value once the replica is idle; the byte difference is the more direct signal.

During the insert, a user reading from the replica sees the table as it was before the import, and a query like `count(*)` returns a smaller number on every refresh until the replica catches up. On a busier system, or a replica with a slower disk, the same import can put a replica minutes behind. That's why lag in bytes and seconds belongs on a dashboard, with an alert.
