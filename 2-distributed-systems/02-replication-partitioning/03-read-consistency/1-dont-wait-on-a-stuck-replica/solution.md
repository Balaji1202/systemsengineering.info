Add a flag, a scheduled check, and a guard in `load`:

```java
static volatile boolean replicaHealthy = true;

static void startLagMonitor() {
    var scheduler = Executors.newSingleThreadScheduledExecutor();
    scheduler.scheduleAtFixedRate(() -> {
        try (Connection p = primary.getConnection();
             Connection r = replica.getConnection();
             ResultSet head = p.createStatement().executeQuery("SELECT pg_current_wal_lsn()::text");
             ResultSet replayed = r.createStatement().executeQuery("SELECT pg_last_wal_replay_lsn()::text")) {
            head.next();
            replayed.next();
            try (PreparedStatement diff = p.prepareStatement("SELECT pg_wal_lsn_diff(?::pg_lsn, ?::pg_lsn)")) {
                diff.setString(1, head.getString(1));
                diff.setString(2, replayed.getString(1));
                try (ResultSet rs = diff.executeQuery()) {
                    rs.next();
                    replicaHealthy = rs.getLong(1) < 5L * 1024 * 1024;
                }
            }
        } catch (SQLException e) {
            replicaHealthy = false;                 // can't tell: assume the worst
        }
    }, 0, 1, TimeUnit.SECONDS);
}
```

Call `startLagMonitor()` in `main` after creating the pools (and import `java.util.concurrent.TimeUnit`). Then in `load`:

```java
HikariDataSource source = replicaHealthy ? replica : primary;
if (source == replica && trackLsn && minLsn != null && !replicaCaughtUp(minLsn, 50)) {
    source = primary;
}
```

With replay paused, `ProfileCheck` alone writes only a few hundred kilobytes of WAL, so the replica crosses 5 MB only if something else writes too. To see the switch, pause replay and generate some WAL on the primary:

```bash
docker exec pg-replica psql -U postgres -c "SELECT pg_wal_replay_pause()"
docker exec pg-primary psql -U postgres -c "CREATE TABLE wal_filler AS SELECT g, repeat('x', 100) p FROM generate_series(1, 200000) g"
sleep 2
java ProfileCheck.java
docker exec pg-replica psql -U postgres -c "SELECT pg_wal_replay_resume()"
sleep 3
java ProfileCheck.java
```

A typical run, before pausing, while paused, and after resuming:

```
0 of 1000 reads were stale; 1000 served by the replica; read p50 3.55 ms, p99 4.13 ms
0 of 1000 reads were stale; 0 served by the replica; read p50 0.50 ms, p99 1.00 ms
0 of 1000 reads were stale; 1000 served by the replica; read p50 3.73 ms, p99 3.97 ms
```

While the replica was marked unhealthy, reads went straight to the primary with no 50 ms wait. (In this run, post-write reads from the replica took about 3.5 ms, most of it the short poll until the replica caught up; reading the primary is faster, but every read there is load the primary has to carry.) After resuming, the replica caught up, the flag flipped back, and reads returned to it.

Two design notes. The threshold could be in seconds rather than bytes; bytes are precise, seconds are easier to explain to people. And the health check also covers "replica unreachable": a failed check counts as unhealthy, so a dead replica costs one failed check a second instead of one slow request per read.
