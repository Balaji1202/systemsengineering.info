Create the data in `psql` (`docker exec -it se-postgres psql -U postgres -d shop`):

```sql
CREATE TABLE activity_events (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id    int NOT NULL,
    kind       text NOT NULL,
    created_at timestamptz NOT NULL
);
INSERT INTO activity_events (user_id, kind, created_at)
SELECT 1 + (random() * 9999)::int,
       (ARRAY['login', 'order', 'comment', 'like'])[1 + (random() * 3)::int],
       '2026-01-01'::timestamptz + random() * interval '330 days'
FROM generate_series(1, 5000000);
CREATE INDEX activity_events_user_time ON activity_events (user_id, created_at);
VACUUM ANALYZE activity_events;
```

The benchmark:

```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.util.ArrayList;
import java.util.List;
import redis.clients.jedis.Jedis;
import redis.clients.jedis.params.ZRangeParams;

public class FeedBench {
    static final int USERS = 200;

    public static void main(String[] args) throws Exception {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");
        int redisPort = Integer.parseInt(System.getenv().getOrDefault("REDIS_PORT", "6379"));
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"));
             Jedis redis = new Jedis("localhost", redisPort)) {

            // Copy the 200 users' events into Redis sorted sets, scored by time.
            try (PreparedStatement ps = db.prepareStatement(
                    "SELECT user_id, id, kind, extract(epoch FROM created_at) FROM activity_events WHERE user_id <= ?")) {
                ps.setInt(1, USERS);
                ResultSet rs = ps.executeQuery();
                while (rs.next()) {
                    redis.zadd("feed:" + rs.getInt(1), rs.getDouble(4), rs.getLong(2) + ":" + rs.getString(3));
                }
            }

            PreparedStatement feed = db.prepareStatement(
                    "SELECT id, kind, created_at FROM activity_events WHERE user_id = ? ORDER BY created_at DESC LIMIT 20");
            Call postgres = user -> {
                feed.setInt(1, user);
                try (ResultSet rs = feed.executeQuery()) { while (rs.next()) { } }
            };
            Call sortedSet = user -> redis.zrange("feed:" + user, ZRangeParams.zrangeParams(0, 19).rev());

            measure(postgres);    // warm up the JIT, the connection and the caches
            measure(sortedSet);
            report("Postgres (index)", measure(postgres));
            report("Redis sorted set", measure(sortedSet));

            for (int u = 1; u <= USERS; u++) redis.del("feed:" + u);
        }
    }

    interface Call { void run(int user) throws Exception; }

    static double[] measure(Call call) throws Exception {
        List<Double> ms = new ArrayList<>();
        for (int round = 0; round < 10; round++) {
            for (int user = 1; user <= USERS; user++) {
                long t0 = System.nanoTime();
                call.run(user);
                ms.add((System.nanoTime() - t0) / 1e6);
            }
        }
        return ms.stream().mapToDouble(Double::doubleValue).sorted().toArray();
    }

    static void report(String name, double[] sorted) {
        System.out.printf("%-22s p50 %.2f ms   p99 %.2f ms%n", name,
                sorted[sorted.length / 2], sorted[(int) Math.ceil(sorted.length * 0.99) - 1]);
    }
}
```

Put the two jars in your `lib` folder and run it with both on the class path (it reads `DB_URL` and `REDIS_PORT` if you use other ports):

```bash
java -cp 'lib/*' FeedBench.java
```

Two typical runs on a MacBook (Apple M5), Postgres 18 and Redis 8 in Docker on the same machine:

```
Postgres (index)       p50 0.10 ms   p99 0.26 ms
Redis sorted set       p50 0.08 ms   p99 0.21 ms

Postgres (index)       p50 0.09 ms   p99 0.17 ms
Redis sorted set       p50 0.08 ms   p99 0.17 ms
```

For the ADR: "On 5M events, the indexed Postgres query returned a user's last 20 events at p99 0.17 to 0.26 ms, and Redis sorted sets at 0.17 to 0.21 ms, both about 100× under our 20 ms target. Redis's advantage is within run-to-run noise and doesn't justify a second datastore."

Note what this benchmark doesn't measure: a network between app and database (which adds the same fraction of a millisecond to both), concurrency at 2,000 requests per second, and cold caches. A fuller test would run the reads concurrently at the target rate, which is what [load testing](info:load-testing) covers.
