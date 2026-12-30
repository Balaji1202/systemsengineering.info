# Sizing connection pools

Opening a database connection is expensive: a TCP handshake, often TLS, authentication, and on Postgres a new server process. And a database can accept only so many. Your service shares a small set of them through a **connection pool**. [Connection pools](https://balaji1202.github.io/java.info/connection-pool.html) on java.info shows how to set up HikariCP in a Spring Boot app.

This article is about the number in `maximumPoolSize`. Most teams pick it by feel, usually too large. We'll measure what pool size does to throughput, see what happens when there are too many connections, and put a pooler, PgBouncer, in front of the database.

## Why Postgres connections are expensive

Postgres runs **one operating system process per connection**. Each process has its own memory (several megabytes, more for big queries), opening it costs authentication and possibly a TLS handshake, and every active process competes for the same CPUs, locks, and caches. `max_connections` defaults to 100.

More connections don't mean more work done. A database with 2 CPU cores can run 2 queries at any moment. A hundred connections that all want to run just take turns, and taking turns has a cost.

## Measured: pool size against throughput

Here's a Postgres 18 container limited to 2 CPUs, on port 5434 so it doesn't clash with `se-postgres`, loaded with `pgbench`'s sample data (`-s 10` makes 1 million rows in `pgbench_accounts`). Port 6432 is for PgBouncer, later in the article:

```bash
docker run -d --name pool-pg --cpus=2 -e POSTGRES_PASSWORD="$PGPASSWORD" \
  -p 127.0.0.1:5434:5432 -p 127.0.0.1:6432:6432 postgres:18
docker exec pool-pg pgbench -i -s 10 -U postgres postgres
```

The program runs **200 concurrent clients** (virtual threads) that share one HikariCP pool. Each client borrows a connection, runs a query that sums 2,000 rows, and returns it. It repeats for 10 seconds per pool size.

The Maven dependency, if you're following along in a project:

```xml
<dependency>
    <groupId>com.zaxxer</groupId>
    <artifactId>HikariCP</artifactId>
    <version>7.1.0</version>
</dependency>
```

```java
import com.zaxxer.hikari.*;
import java.sql.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

public class PoolSweep {
    public static void main(String[] args) throws Exception {
        for (int size : new int[] {2, 4, 8, 16, 32, 64}) {
            var config = new HikariConfig();
            config.setJdbcUrl(System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5434/postgres"));
            config.setUsername("postgres");
            config.setPassword(System.getenv("PGPASSWORD"));
            config.setMaximumPoolSize(size);
            config.setConnectionTimeout(30_000);
            try (var ds = new HikariDataSource(config)) {
                run(ds, size);
            }
        }
    }

    static void run(HikariDataSource ds, int size) throws Exception {
        var done = new LongAdder();
        var waitNanos = new LongAdder();
        var holdNanos = new LongAdder();
        long end = System.nanoTime() + 10_000_000_000L;
        try (var clients = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int c = 0; c < 200; c++) {
                clients.submit(() -> {
                    var rnd = ThreadLocalRandom.current();
                    while (System.nanoTime() < end) {
                        long t0 = System.nanoTime();
                        try (var conn = ds.getConnection()) {
                            long t1 = System.nanoTime();
                            try (var st = conn.prepareStatement(
                                    "SELECT sum(abalance) FROM pgbench_accounts WHERE aid BETWEEN ? AND ? + 2000")) {
                                int from = rnd.nextInt(1, 998_000);
                                st.setInt(1, from);
                                st.setInt(2, from);
                                st.executeQuery().close();
                            }
                            holdNanos.add(System.nanoTime() - t1);
                            waitNanos.add(t1 - t0);
                            done.increment();
                        }
                    }
                    return null;
                });
            }
        }
        long n = done.sum();
        System.out.printf("pool %3d | %6.0f queries/s | wait for connection %6.1f ms | hold %5.2f ms%n",
            size, n / 10.0, waitNanos.sum() / 1e6 / n, holdNanos.sum() / 1e6 / n);
    }
}
```

With HikariCP and its dependency `slf4j-api` in `lib` next to the PostgreSQL driver, run `java -cp "lib/*" PoolSweep.java`. A typical run:

```
pool   2 |   7195 queries/s | wait for connection   27.5 ms | hold  0.28 ms
pool   4 |  11425 queries/s | wait for connection   17.2 ms | hold  0.35 ms
pool   8 |  10387 queries/s | wait for connection   18.6 ms | hold  0.76 ms
pool  16 |   6526 queries/s | wait for connection   28.3 ms | hold  2.37 ms
pool  32 |   5376 queries/s | wait for connection   31.9 ms | hold  5.29 ms
pool  64 |   5388 queries/s | wait for connection   28.4 ms | hold  8.69 ms
```

Throughput peaks at a pool of **4**, twice the database's cores, and then **falls**: a pool of 32 does less than half the work of a pool of 4. Look at the last column to see why. With 4 connections, each query holds its connection for 0.35 ms. With 32, the same query takes 5.3 ms, because 32 queries now fight over 2 CPUs inside the database. The clients' total time (wait plus hold) didn't improve either: the queue just moved from the pool, where it's cheap and orderly, into the database, where it's expensive.

[Little's law](info:latency-throughput-queueing) checks the numbers: at pool size 4, `11,425 queries/s × 0.35 ms ≈ 4` connections busy, which is the whole pool.

```smart header="Where the knee is"
The peak depends on the workload. CPU-bound queries peak near the number of database cores. Queries that wait on disk or on locks peak higher, because a waiting connection leaves the CPU free for another. A common starting point is 2 to 4 times the database's cores **for all clients together**, then measure.
```

## Too many connections

Now let's go past the limit. This is `pgbench -S` (read-only primary-key lookups) against the same container, run from a second container so the load generator doesn't share the database's 2 CPUs:

```bash
docker run --rm --network container:pool-pg -e PGPASSWORD="$PGPASSWORD" postgres:18 \
  pgbench -h 127.0.0.1 -p 5432 -U postgres -S -T 15 -c 90 -j 4 postgres
```

`--network container:pool-pg` puts the second container in the first one's network, so `127.0.0.1` is the database. Change `-c` for each row.

```
clients   tps       average latency
      8   131,859   0.06 ms
     32    79,847   0.40 ms
     90    59,340   1.52 ms
    150   FATAL:  sorry, too many clients already
```

(One typical run per row on a laptop; repeated runs vary by 10 to 20%.)

From 8 to 90 clients, throughput fell by half and latency grew 25 times. At 150 the database refused new connections: with `max_connections = 100`, the 101st client gets an error, which in production means an outage for whatever was behind it.

That limit is easy to reach. The total number of connections is **instances × pool size**. Twenty instances with a pool of 10 each is 200 connections. A deploy that briefly runs old and new instances side by side doubles it.

## PgBouncer: a pool in front of the database

A **pooler** is a small proxy that clients connect to as if it were the database. It keeps a few real database connections and shares them among many client connections. PgBouncer is the common one for Postgres; managed databases offer similar proxies (for example Amazon RDS Proxy).

PgBouncer has three modes:

- **Session pooling**: a client keeps one database connection for as long as it stays connected. Safe, but little sharing.
- **Transaction pooling**: a client gets a database connection only for the duration of a transaction, then it goes back to the pool. Maximum sharing, with restrictions (below).
- **Statement pooling**: per statement, which breaks multi-statement transactions. Rarely usable.

A minimal configuration for transaction pooling with 8 database connections per database and user:

```text
[databases]
* = host=127.0.0.1 port=5432

[pgbouncer]
listen_port = 6432
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/userlist.txt
pool_mode = transaction
default_pool_size = 8
max_client_conn = 1000
```

To try it, install PgBouncer inside the database container (the `postgres:18` image is Debian with the PostgreSQL package repository configured), write the configuration above with three more lines, and copy the `postgres` user's password hash into the `auth_file`:

```bash
docker exec pool-pg sh -c 'apt-get update && apt-get install -y pgbouncer'
docker exec -it -u postgres pool-pg bash
mkdir -p /tmp/pgb && cd /tmp/pgb
# write pgbouncer.ini: the configuration above, plus
#   listen_addr = *                           (accept connections from outside the container)
#   pidfile = /tmp/pgb/pgbouncer.pid          (required to run in the background)
#   and auth_file = /tmp/pgb/userlist.txt
psql -tAc "SELECT format('\"%s\" \"%s\"', rolname, rolpassword) FROM pg_authid WHERE rolname = 'postgres'" > userlist.txt
pgbouncer -d pgbouncer.ini
```

Then run the same pgbench with `-p 6432`. To count the real database connections in the middle of a run: `docker exec pool-pg psql -U postgres -tAc "SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'"` (it counts its own connection too).

The same pgbench runs through PgBouncer 1.26 (port 6432), counting the real database connections in the middle of each run:

```
clients   tps      average latency   database connections
      8   71,608   0.11 ms           8
     90   55,393   1.63 ms           8
    400   73,786   5.42 ms           8
```

Four hundred clients ran **without a single error** on 8 database connections. Latency grew with the number of clients because they now queue at PgBouncer for one of 8 connections, and that's the right place to queue: bounded, cheap, and outside the database.

PgBouncer didn't raise peak throughput here. At 8 clients it was slower than connecting directly, because every query takes an extra hop and PgBouncer itself ran inside the same 2-CPU container. Its value is elsewhere: it turns "too many clients" errors into a queue, it protects the database from **connection storms** (200 restarting instances opening connections at once), and it keeps the database's process count and memory low.

```warn header="Transaction pooling breaks session state"
In transaction mode, two consecutive transactions from your app can run on different database connections, and your next transaction can run on a connection another client just used. Anything tied to the *session* leaks or disappears: `SET` (including the `SET app.tenant = ...` that row-level security setups often use), session-level advisory locks, `LISTEN`/`NOTIFY`, and temporary tables. Use `SET LOCAL` inside a transaction instead. Task 2 shows the leak.
```

## The application pool's other settings

Pool size is the number everyone argues about. A few other HikariCP settings matter as much:

- **`connectionTimeout`**: how long `getConnection()` waits before throwing. The default is 30 seconds, which means a request can queue for 30 seconds behind a full pool and then fail anyway. Set it to a fraction of your request's own timeout so overload fails fast. Task 1 shows it.
- **`maxLifetime`**: connections are retired after this age, so that after a database failover or a pooler restart they reconnect somewhere healthy.
- **`minimumIdle`**: HikariCP recommends leaving it equal to the maximum (a fixed-size pool) for predictable behavior.
- **Leak detection** (`leakDetectionThreshold`): logs a stack trace when a connection is held longer than the threshold, which finds code that forgets to close one.

And watch these in production: time spent waiting for a connection (the saturation signal), active against maximum connections, and `idle in transaction` sessions in `pg_stat_activity`. A connection that's `idle in transaction` belongs to code that opened a transaction and then did something else, often an HTTP call, while holding the connection and its locks.

```warn header="Don't hold a connection while waiting on something else"
Calling another service, or an LLM, inside a database transaction holds a pooled connection for the whole call. A 2-second downstream call with a pool of 10 caps the endpoint at 5 requests per second. Read what you need, release the connection, make the call, then open a new transaction to write the result.
```

## Sizing, step by step

1. **Measure how long a request holds a connection**, and multiply by the peak rate (Little's law). At 1,000 transactions per second holding a connection for 5 ms each, `1,000 × 0.005 = 5` connections are busy on average. Add headroom for bursts: maybe 10. Not 100.
2. **Compare with what the database can run.** Roughly 2 to 4 times its cores in total, across all clients, unless measurements say otherwise.
3. **Divide by the number of instances**, including the extra instances during deploys and autoscaling peaks. If the per-instance number gets too small to absorb bursts, put PgBouncer in front of the database and give each instance a modest pool of PgBouncer connections.
4. **Load test** with the real query mix and watch the knee, as above.

## Summary

- Postgres uses one process per connection. Past a small multiple of the database's cores, more connections lower throughput and raise latency.
- In the measurement, 200 clients got the most work done with a pool of 4 on a 2-CPU database; a pool of 32 did less than half as much.
- Total connections are instances × pool size; going past `max_connections` gives errors, not slowness.
- PgBouncer in transaction mode served 400 clients on 8 database connections without errors. It breaks session-level state: use `SET LOCAL`.
- Set `connectionTimeout` low enough to fail fast, monitor pool wait time, and never hold a connection while calling another service.
- Size from Little's law (rate × hold time), cap by the database's cores, and verify with a load test.
