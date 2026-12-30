# Reads that never go back in time

In a replicated database each part works: the primary accepts the write, and the replica catches up a moment later. Put together, users still see their own changes vanish. In [replication](info:replication) you measured that almost every read sent to a replica right after a write missed it. This article fixes that, in a real service, and proves the fix with numbers.

## The guarantees users notice

Three guarantees cover almost every complaint about stale data:

- **Read-your-writes** (read-after-write consistency): after you change something, you see your change. Other users may see it a moment later; that's usually fine.
- **Monotonic reads:** once you've seen a value, you never see an older one. Without it, a comment appears, then disappears on refresh, then reappears.
- **Consistent prefix:** you see changes in the order they happened, never an answer without its question.

None of them requires every read to go to the primary. They require the service to know, for a particular user, how fresh a read must be.

## Ways to read your own writes

1. **Primary-after-write window.** After a user writes, send that user's reads to the primary for a few seconds. Simple. Costs: extra load on the primary, and per-user state ("wrote at 12:00:03") that every app server must see, so it goes in a cookie or a shared store, not in one server's memory. And the window is a guess: if lag ever exceeds it, users see stale data again.
2. **Read from the primary for data the user owns.** Profile and settings pages always read from the primary; public pages read from replicas. Easy to reason about, if the split is clean.
3. **Track the write's log position.** After a write, the service returns the primary's WAL position (its LSN). The client sends it back on later reads. The service uses a replica only if that replica has replayed at least that far; otherwise it waits briefly, or reads from the primary. Precise: the replica is used whenever it's caught up, which is almost always.
4. **Synchronous replay for critical writes.** `SET LOCAL synchronous_commit = remote_apply` in just the transactions whose result must be visible on replicas immediately. Costs latency on those writes only, and needs `synchronous_standby_names` set.

We'll build number 3.

![Tracking the commit's WAL position from write to read](read-consistency-lsn-flow.svg)

Postgres gives us the pieces:

- `pg_current_wal_lsn()` on the primary: the current end of the WAL. Called right after a commit, it's at or past that commit.
- `pg_last_wal_replay_lsn()` on a replica: how far it has replayed.
- The `pg_lsn` type, whose values compare with `>=`.

## The service

A small profile service with two endpoints, using the `pg-primary` (port 5433) and `pg-replica` (port 5434) containers from [replication](info:replication). It uses HikariCP for the two connection pools ([connection pools](https://balaji1202.github.io/java.info/connection-pool.html)):

```xml
<dependency>
  <groupId>com.zaxxer</groupId>
  <artifactId>HikariCP</artifactId>
  <version>7.1.0</version>
</dependency>
<dependency>
  <groupId>org.postgresql</groupId>
  <artifactId>postgresql</artifactId>
  <version>42.7.15</version>
</dependency>
```

HikariCP logs through SLF4J, so for single-file runs your `lib` folder also needs the `slf4j-api` and `slf4j-simple` jars, as in [the ledger](info:ledger). Without them the service stops at startup with `NoClassDefFoundError: org/slf4j/LoggerFactory`.

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import static java.nio.charset.StandardCharsets.UTF_8;

public class ProfileService {
    static HikariDataSource primary, replica;
    static boolean trackLsn;                       // false: always read the replica (the bug)

    public static void main(String[] args) throws Exception {
        trackLsn = args.length > 0 && args[0].equals("lsn");
        primary = pool(System.getenv().getOrDefault("PRIMARY_URL", "jdbc:postgresql://localhost:5433/postgres"));
        replica = pool(System.getenv().getOrDefault("REPLICA_URL", "jdbc:postgresql://localhost:5434/postgres"));
        try (Connection c = primary.getConnection()) {
            c.createStatement().execute(
                    "CREATE TABLE IF NOT EXISTS user_profiles (user_id bigint PRIMARY KEY, display_name text NOT NULL)");
        }

        HttpServer server = HttpServer.create(new InetSocketAddress(Integer.parseInt(System.getenv().getOrDefault("PORT", "8080"))), 0);
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.createContext("/profile", ex -> {
            try {
                if (ex.getRequestMethod().equals("POST")) save(ex); else load(ex);
            } catch (SQLException | InterruptedException e) {
                send(ex, 500, e.getMessage());
            }
        });
        server.start();
        System.out.println("listening, read-your-writes " + (trackLsn ? "on" : "off"));
    }

    // POST /profile?user=7&name=Ada -> writes to the primary, returns the commit's WAL position
    static void save(HttpExchange ex) throws IOException, SQLException {
        Map<String, String> q = query(ex);
        String lsn;
        try (Connection c = primary.getConnection();
             PreparedStatement ps = c.prepareStatement("""
                     INSERT INTO user_profiles (user_id, display_name) VALUES (?, ?)
                     ON CONFLICT (user_id) DO UPDATE SET display_name = EXCLUDED.display_name""")) {
            ps.setLong(1, Long.parseLong(q.get("user")));
            ps.setString(2, q.get("name"));
            ps.executeUpdate();                                 // autocommit: committed here
            try (ResultSet rs = c.createStatement().executeQuery("SELECT pg_current_wal_lsn()::text")) {
                rs.next();
                lsn = rs.getString(1);                          // at or after our commit
            }
        }
        ex.getResponseHeaders().set("X-Min-LSN", lsn);
        send(ex, 204, null);
    }

    // GET /profile?user=7, with the X-Min-LSN header the client got from its last write
    static void load(HttpExchange ex) throws IOException, SQLException, InterruptedException {
        long user = Long.parseLong(query(ex).get("user"));
        String minLsn = ex.getRequestHeaders().getFirst("X-Min-LSN");
        HikariDataSource source = replica;
        if (trackLsn && minLsn != null && !replicaCaughtUp(minLsn, 50)) {
            source = primary;                                   // replica too far behind: fall back
        }
        try (Connection c = source.getConnection();
             PreparedStatement ps = c.prepareStatement("SELECT display_name FROM user_profiles WHERE user_id = ?")) {
            ps.setLong(1, user);
            try (ResultSet rs = ps.executeQuery()) {
                ex.getResponseHeaders().set("X-Served-By", source == primary ? "primary" : "replica");
                if (rs.next()) send(ex, 200, rs.getString(1)); else send(ex, 404, "not found");
            }
        }
    }

    /** Wait up to maxWaitMs for the replica to replay past lsn. */
    static boolean replicaCaughtUp(String lsn, long maxWaitMs) throws SQLException, InterruptedException {
        long deadline = System.nanoTime() + maxWaitMs * 1_000_000;
        try (Connection c = replica.getConnection();
             PreparedStatement ps = c.prepareStatement("SELECT pg_last_wal_replay_lsn() >= ?::pg_lsn")) {
            ps.setString(1, lsn);
            while (true) {
                try (ResultSet rs = ps.executeQuery()) {
                    rs.next();
                    if (rs.getBoolean(1)) return true;
                }
                if (System.nanoTime() > deadline) return false;
                Thread.sleep(2);
            }
        }
    }

    static HikariDataSource pool(String url) {
        HikariConfig config = new HikariConfig();
        config.setJdbcUrl(url);
        config.setUsername("postgres");
        config.setPassword(System.getenv("PGPASSWORD"));
        config.setMaximumPoolSize(10);
        return new HikariDataSource(config);
    }

    static Map<String, String> query(HttpExchange ex) {
        Map<String, String> map = new HashMap<>();
        String raw = ex.getRequestURI().getRawQuery();
        if (raw != null) {
            for (String pair : raw.split("&")) {
                String[] kv = pair.split("=", 2);
                map.put(kv[0], kv.length > 1 ? URLDecoder.decode(kv[1], UTF_8) : "");
            }
        }
        return map;
    }

    static void send(HttpExchange ex, int status, String body) throws IOException {
        byte[] bytes = body == null ? new byte[0] : body.getBytes(UTF_8);
        ex.sendResponseHeaders(status, bytes.length == 0 ? -1 : bytes.length);
        if (bytes.length > 0) ex.getResponseBody().write(bytes);
        ex.close();
    }
}
```

The important parts:

- `save` writes to the primary, then asks for `pg_current_wal_lsn()` and returns it in an `X-Min-LSN` header. It's a *minimum*: any replica that has replayed this far has the user's write.
- `load` reads from the replica by default. With read-your-writes on and an `X-Min-LSN` header present, it first checks whether the replica has caught up, polling for up to 50 ms, and **falls back to the primary** if not. It reports which server answered in `X-Served-By`.
- The wait is **bounded**. A read never hangs because a replica is stuck.

The client keeps the last LSN it received and sends it on reads. A browser would keep it in memory or a cookie; here's a test client that does what a user does, save then immediately reload, a thousand times:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.Arrays;

public class ProfileCheck {
    public static void main(String[] args) throws Exception {
        HttpClient http = HttpClient.newHttpClient();
        String base = "http://localhost:" + System.getenv().getOrDefault("PORT", "8080") + "/profile?user=7";
        int n = 1000, stale = 0, fromReplica = 0;
        double[] readMs = new double[n];
        for (int i = 0; i < n; i++) {
            String name = "Ada-" + i;
            HttpResponse<Void> saved = http.send(
                    HttpRequest.newBuilder(URI.create(base + "&name=" + name)).POST(HttpRequest.BodyPublishers.noBody()).build(),
                    HttpResponse.BodyHandlers.discarding());
            String lsn = saved.headers().firstValue("X-Min-LSN").orElseThrow();

            long t0 = System.nanoTime();
            HttpResponse<String> got = http.send(
                    HttpRequest.newBuilder(URI.create(base)).header("X-Min-LSN", lsn).build(),
                    HttpResponse.BodyHandlers.ofString());
            readMs[i] = (System.nanoTime() - t0) / 1e6;
            if (!got.body().equals(name)) stale++;
            if (got.headers().firstValue("X-Served-By").orElse("").equals("replica")) fromReplica++;
        }
        Arrays.sort(readMs);
        System.out.printf("%d of %d reads were stale; %d served by the replica; read p50 %.2f ms, p99 %.2f ms%n",
                stale, n, fromReplica, readMs[n / 2], readMs[(int) (n * 0.99)]);
    }
}
```

## Prove the bug, then the fix

First, run the service with read-your-writes off: every read goes to the replica.

```bash
java -cp 'lib/*' ProfileService.java off &
java ProfileCheck.java
```

Two typical runs on a laptop:

```
152 of 1000 reads were stale; 1000 served by the replica; read p50 0.65 ms, p99 3.21 ms
227 of 1000 reads were stale; 1000 served by the replica; read p50 0.53 ms, p99 2.27 ms
```

Fewer stale reads than the 97% in the replication article, because each request now makes an HTTP round trip that gives the replica time to catch up. Still, one save in five or six shows the user their old name. How many you get depends on how quickly your machine turns a request around: on a faster one, a run had 752 of 1000 stale. Always measure the bug before fixing it: it gives you a baseline, and proves the test can detect the problem at all.

Now with LSN tracking. Stop the first service (`kill %1`) so the port is free, then:

```bash
java -cp 'lib/*' ProfileService.java lsn &
java ProfileCheck.java
```

```
0 of 1000 reads were stale; 1000 served by the replica; read p50 0.77 ms, p99 5.42 ms
0 of 1000 reads were stale; 1000 served by the replica; read p50 0.96 ms, p99 6.01 ms
```

No stale reads, and **every read still went to the replica**: the extra check and the occasional few milliseconds of waiting cost a fraction of a millisecond at the median. (On the faster machine, where most reads arrived before the replica had caught up, the median rose to about 3 ms instead: most reads waited one 2 ms poll. That's still far below a trip to a primary in another region.) That's the advantage over "read from the primary after a write": the primary carries no extra load.

## Break it on purpose

What happens when the replica stops keeping up? Pause its replay, which freezes it at its current state:

```bash
docker exec pg-replica psql -U postgres -c "SELECT pg_wal_replay_pause()"
java ProfileCheck.java
docker exec pg-replica psql -U postgres -c "SELECT pg_wal_replay_resume()"
```

```
0 of 1000 reads were stale; 0 served by the replica; read p50 52.32 ms, p99 56.26 ms
```

Still correct: every read fell back to the primary. But each one first waited the full 50 ms for a replica that was never going to catch up. With a stuck replica and real traffic, that's 50 ms added to every post-write read, plus a polling query against the replica each time. The first task fixes this by noticing the lag once, instead of on every request.

```warn header="Never wait without a limit"
A read path that waits "until the replica catches up" turns a stuck replica into hung requests, exhausted thread pools, and an outage of the whole service. Every wait needs a deadline and a fallback: read the primary, or return an error the client understands.
```

## Watch the lag

Lag deserves a metric and an alert of its own, measured on the primary (`pg_stat_replication`, as in [replication](info:replication)) or on the replica:

```sql
-- on the replica: how long since it last applied a transaction from the primary
SELECT now() - pg_last_xact_replay_timestamp() AS replay_delay;
```

Careful with that query: if the primary is idle, nothing new arrives to replay, so `replay_delay` grows even though the replica is fully caught up. Compare positions (`pg_last_wal_receive_lsn()` and `pg_last_wal_replay_lsn()` on the replica, or `pg_stat_replication` on the primary) when you need precision.

Decide in advance at what lag the service stops using a replica at all, and alert well before that.

## Monotonic reads and consistent prefix

LSN tracking gives more than read-your-writes. If the client remembers the **highest** LSN it has *seen* (from reads as well as writes, if the service returns the replica's LSN with each response), then it can never be served data older than what it already saw: that's monotonic reads, even across several replicas. The simpler alternative is to pin each user to one replica (for example by hashing the user id), which works until that replica fails over.

Consistent prefix comes free with a single Postgres primary: every replica replays one log, in order, so it always shows a state the primary actually had. It becomes a real problem when data is split across partitions that replicate independently ([partitioning](info:partitioning)); there, causally related writes need to go to the same partition, or carry explicit ordering.

## What goes wrong in real systems

- **"It works in tests."** With one user and no load, lag is tiny; in production under load it isn't.
- **No fallback** when the replica is lagging or down, or a fallback with no time limit.
- **Per-user state on one app server:** the "recently wrote" flag lives in memory on server A, and the next request lands on server B.
- **Caches in front of replicas,** which keep serving the stale value after the replica catches up.
- **A failover during the window:** the LSN from the old primary means nothing on a new timeline. Treat an unknown or impossible LSN as "read from the primary".

## Summary

- Users notice three guarantees: read-your-writes, monotonic reads, and consistent prefix.
- Read-your-writes options: route a user's reads to the primary for a while, read owned data from the primary, track the write's LSN, or use `remote_apply` for critical writes.
- LSN tracking returned `pg_current_wal_lsn()` after each write; reads used the replica only once `pg_last_wal_replay_lsn()` had reached it. Stale reads went from about 20% to 0, with every read still served by the replica.
- Bound every wait and fall back to the primary. A paused replica made each post-write read wait 50 ms before falling back.
- Monitor lag in bytes and seconds, and decide in advance at what lag a replica is taken out of rotation.
