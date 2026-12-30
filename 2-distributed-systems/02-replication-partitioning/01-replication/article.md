# Replication

A user reports a bug: "I just saved my profile, but the page still shows the old name." It looks like a caching problem. Often the real cause is **replication lag**: the write went to one database server, and the read that followed was answered by another one that hadn't caught up yet.

**Replication** keeps a copy of the same data on several machines. There are three reasons to do it:

- **Availability:** if one machine dies, another can take over.
- **Read scaling:** spread read queries over several copies.
- **Latency:** put a copy close to users in another region.

This article covers how the most common kind works, runs it with two real Postgres servers, and measures what it does to the data you read.

## Single-leader replication

One server, the **leader** (Postgres calls it the **primary**), accepts all writes. It sends every change, in order, to its **followers** (**replicas**, or **standbys**), which apply them. Reads can go to the leader or to any follower.

![A primary streaming its WAL to two replicas](replication-leader-followers.svg)

In Postgres this is **streaming replication**, and it reuses something you already know. The primary writes every change to its write-ahead log ([crash safety](info:crash-safety)); a sender process streams those WAL records to each replica; the replica **replays** them, exactly as it would during crash recovery. A replica is the same database, a little behind.

## Asynchronous and synchronous

When the primary commits, does it wait for a replica?

- **Asynchronous** (the default): the primary confirms the commit to the client without waiting for any replica. Writes are fast, and the primary keeps working even if every replica is down. But replicas lag behind, and if the primary dies, commits that hadn't reached a replica yet are lost ([failover](info:failover-split-brain) measures this).
- **Synchronous:** the primary waits until a replica confirms before telling the client "committed". An acknowledged commit survives the loss of the primary. Every commit is slower, and if the synchronous replica is down, commits wait.
- **Semi-synchronous** or **quorum**: wait for one (or some) of several replicas. A compromise between the two.

In Postgres, `synchronous_standby_names` on the primary says which replicas count, and the `synchronous_commit` setting says how far to wait: `on` waits until a synchronous replica has flushed the change to disk, and `remote_apply` waits until it has also *replayed* it, so it's visible to queries there.

## Run a replica

You need two Postgres servers. Run them as two containers on their own Docker network, next to your `se-postgres`. Set two environment variables first: `PGPASSWORD` for the `postgres` user and `REPL_PASSWORD` for a replication user.

```bash
docker network create pgnet
docker run -d --name pg-primary --network pgnet -p 127.0.0.1:5433:5432 \
  -e POSTGRES_PASSWORD="$PGPASSWORD" postgres:18

# a role that's allowed to stream WAL, and a pg_hba.conf line letting it connect
docker exec pg-primary psql -U postgres \
  -c "CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD '$REPL_PASSWORD'"
docker exec pg-primary bash -c \
  'echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"'
docker exec pg-primary psql -U postgres -c "SELECT pg_reload_conf()"
```

The replica starts from a copy of the primary's data, taken with `pg_basebackup`, then streams from there:

```bash
docker run -d --name pg-replica --network pgnet -p 127.0.0.1:5434:5432 --user postgres \
  -e PGPASSWORD="$REPL_PASSWORD" postgres:18 \
  bash -c '{ test -s "$PGDATA/PG_VERSION" || pg_basebackup -h pg-primary -U replicator -D "$PGDATA" -R -X stream -c fast; } && exec postgres'
```

- `-R` writes the settings that make the copy start as a replica of `pg-primary`.
- `-X stream` streams the WAL generated during the copy, so the copy is consistent.
- `-c fast` asks the primary for an immediate checkpoint instead of waiting for the next scheduled one.
- `test -s "$PGDATA/PG_VERSION" ||` skips the copy when the data folder already holds a database, so `docker stop pg-replica` and `docker start pg-replica` work later (without it, the restarted container fails with `directory ... exists but is not empty`).

Check it from the primary:

```bash
docker exec pg-primary psql -U postgres -c "SELECT client_addr, state, sync_state FROM pg_stat_replication"
```

```
  client_addr  |   state   | sync_state 
---------------+-----------+------------
 192.168.107.3 | streaming | async
(1 row)
```

And on the replica, `SELECT pg_is_in_recovery()` returns `t`: it's replaying, and it refuses writes.

## How stale is a replica?

Now the experiment: write a row on the primary, and **immediately** read it back from the replica. Three thousand times.

```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.util.Arrays;

public class StaleReads {
    public static void main(String[] args) throws Exception {
        String mode = args.length > 0 ? args[0] : "on";           // synchronous_commit for the writer
        String password = System.getenv("PGPASSWORD");
        String primaryUrl = System.getenv().getOrDefault("PRIMARY_URL", "jdbc:postgresql://localhost:5433/postgres");
        String replicaUrl = System.getenv().getOrDefault("REPLICA_URL", "jdbc:postgresql://localhost:5434/postgres");
        try (Connection primary = DriverManager.getConnection(primaryUrl, "postgres", password);
             Connection replica = DriverManager.getConnection(replicaUrl, "postgres", password)) {

            primary.createStatement().execute("CREATE TABLE IF NOT EXISTS profiles (id bigserial PRIMARY KEY, name text)");
            primary.createStatement().execute("SET synchronous_commit = " + mode);
            PreparedStatement write = primary.prepareStatement("INSERT INTO profiles (name) VALUES ('Ada') RETURNING id");
            PreparedStatement read = replica.prepareStatement("SELECT name FROM profiles WHERE id = ?");

            int n = 3000, stale = 0;
            double[] commitMs = new double[n];
            for (int i = 0; i < n; i++) {
                long t0 = System.nanoTime();
                long id;
                try (ResultSet rs = write.executeQuery()) { rs.next(); id = rs.getLong(1); }   // committed
                commitMs[i] = (System.nanoTime() - t0) / 1e6;

                read.setLong(1, id);                                    // read it back at once
                try (ResultSet rs = read.executeQuery()) {
                    if (!rs.next()) stale++;
                }
            }
            Arrays.sort(commitMs);
            System.out.printf("synchronous_commit=%s: %,d of %,d reads (%.1f%%) did not see the row; commit p50 %.2f ms, p99 %.2f ms%n",
                    mode, stale, n, 100.0 * stale / n, commitMs[n / 2], commitMs[(int) (n * 0.99)]);
        }
    }
}
```

```bash
java -cp lib/postgresql-42.7.15.jar StaleReads.java on
```

Two typical runs on a laptop, both containers on the same machine:

```
synchronous_commit=on: 2,917 of 3,000 reads (97.2%) did not see the row; commit p50 1.18 ms, p99 4.81 ms
synchronous_commit=on: 2,927 of 3,000 reads (97.6%) did not see the row; commit p50 0.99 ms, p99 3.96 ms
```

Almost **every** immediate read missed the row, with both servers on one computer and no real network between them. The replica is only a fraction of a millisecond behind, but a read sent right after the commit arrives within that fraction. Replication lag isn't an exotic failure; it's the normal state.

Now make the primary wait until the replica has replayed each commit. Tell the primary that any replica counts as synchronous, then run the writer with `remote_apply`:

```bash
docker exec pg-primary psql -U postgres \
  -c "ALTER SYSTEM SET synchronous_standby_names = '*'" -c "SELECT pg_reload_conf()"
java -cp lib/postgresql-42.7.15.jar StaleReads.java remote_apply
```

```
synchronous_commit=remote_apply: 0 of 3,000 reads (0.0%) did not see the row; commit p50 1.21 ms, p99 6.58 ms
synchronous_commit=remote_apply: 0 of 3,000 reads (0.0%) did not see the row; commit p50 3.70 ms, p99 47.93 ms
```

No stale reads, and commits got slower and much less predictable: each one now includes a round trip to the replica and the replica's replay. Across a real network, or another region, that round trip is milliseconds to tens of milliseconds on *every* commit. Turn it back off when you're done:

```bash
docker exec pg-primary psql -U postgres \
  -c "ALTER SYSTEM RESET synchronous_standby_names" -c "SELECT pg_reload_conf()"
```

```warn header="A synchronous replica can stop your writes"
With `synchronous_standby_names` set, if the replica goes down, every commit on the primary waits for it, indefinitely. Even a `CREATE TABLE` hangs. [Failover and split brain](info:failover-split-brain) shows it happening, and why production setups wait for *any one of several* replicas instead of one specific one.
```

## Lag grows under load

Lag gets worse whenever the primary produces changes faster than a replica can apply them: a bulk import, a big migration, a replica with a slower disk, or a long query on the replica that blocks replay. Measure it on the primary:

```sql
SELECT application_name,
       pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn)) AS behind,
       replay_lag
FROM pg_stat_replication;
```

`pg_current_wal_lsn()` is the primary's current position in its log (an **LSN**, log sequence number); `replay_lsn` is how far the replica has replayed. Their difference is how many bytes of changes the replica hasn't applied yet. `replay_lag` estimates the same in time.

Sampling that query while inserting two million rows (about 2.5 seconds of work on the primary), the replica fell about **30 MB** of WAL behind at the peak, and caught up within a second or so after the insert finished. During that window, every read from the replica saw data from before the import.

```warn header="A replica is not a backup"
A replica faithfully replays every change, including `DROP TABLE orders` and a `DELETE` without a `WHERE`, within milliseconds. Backups need history you can restore to a point in time; replication gives you a second copy of the present.
```

## The anomalies to design for

Lag shows up to users in three recognizable ways:

- **Reading your own writes:** a user saves something, the next read goes to a lagging replica, and their change appears to be lost. The profile bug from the start of this article.
- **Monotonic reads:** a user loads a page from an up-to-date replica, then from a lagging one, and sees time go backwards: a comment appears, then disappears.
- **Consistent prefix reads:** related writes appear out of order, such as an answer before its question. This mostly happens when data is split over partitions that replicate independently ([partitioning](info:partitioning)).

Each has standard fixes, which [read consistency](info:read-consistency) builds into a real service. Clients can make the effect stranger: a page that shows the saved value immediately (an optimistic update) and then refetches from a stale replica makes the value flicker back to the old one.

When you're done experimenting (or after the next two articles, which reuse these containers): `docker rm -f pg-primary pg-replica && docker network rm pgnet`.

## What goes wrong in real systems

- **Read-after-write traffic sent to a replica:** profile saves, settings, checkout state.
- **"We have replicas" in a design review,** without saying what they guarantee.
- **No lag monitoring,** so a stuck replica serves hours-old data.
- **Long-running queries on a replica** that hold up replay and increase lag.
- **Treating a replica as a backup.**

## Summary

- Single-leader replication sends every write to one primary, which streams its changes (in Postgres, its WAL) to replicas that replay them.
- Asynchronous replication confirms commits without waiting for replicas: fast, but replicas lag and a failover can lose commits. Synchronous replication waits: no lag for that replica and no loss, but slower commits that can block.
- With an asynchronous replica on the same machine, 97% of reads sent right after a commit missed it. `remote_apply` brought that to zero at the cost of slower, less predictable commits.
- Lag grows whenever the primary writes faster than a replica applies; measure it with `pg_stat_replication`.
- Design for reading your own writes, monotonic reads, and consistent prefix reads. A replica is not a backup.
