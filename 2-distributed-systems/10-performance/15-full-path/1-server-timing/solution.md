Create the pool once, when the class loads, and borrow from it in the handler. Everything else is as in `TimedServer`; the whole program:

```java
import com.sun.net.httpserver.*;
import com.zaxxer.hikari.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadLocalRandom;

public class PooledTimedServer {
    static final HikariDataSource POOL = pool();

    static HikariDataSource pool() {
        var config = new HikariConfig();
        config.setJdbcUrl(System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/perf"));
        config.setUsername("postgres");
        config.setPassword(System.getenv("PGPASSWORD"));
        config.setMaximumPoolSize(4);
        return new HikariDataSource(config);
    }

    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress(8086), 128);
        server.createContext("/orders", ex -> {
            long start = System.nanoTime();
            String traceId = UUID.randomUUID().toString().replace("-", "");          // 32 hex digits
            String spanId = Long.toHexString(ThreadLocalRandom.current().nextLong() | Long.MIN_VALUE); // 16 hex digits
            try (var conn = POOL.getConnection()) {          // borrowed, not opened
                long t0 = System.nanoTime();
                var sb = new StringBuilder("[");
                try (var st = conn.prepareStatement("""
                        SELECT o.id, o.total_cents, c.name
                        FROM orders o JOIN customers c ON c.id = o.customer_id
                        ORDER BY o.created_at DESC LIMIT 50""")) {
                    var rs = st.executeQuery();
                    long t1 = System.nanoTime();                       // query done
                    while (rs.next()) {
                        if (sb.length() > 1) sb.append(',');
                        sb.append("{\"id\":").append(rs.getLong(1))
                          .append(",\"totalCents\":").append(rs.getLong(2))
                          .append(",\"customer\":\"").append(rs.getString(3)).append("\"}");
                    }
                    byte[] body = sb.append(']').toString().getBytes(StandardCharsets.UTF_8);
                    long t2 = System.nanoTime();                       // JSON built
                    var h = ex.getResponseHeaders();
                    h.set("Content-Type", "application/json");
                    h.set("Server-Timing", String.format(
                        "conn;dur=%.1f, db;dur=%.1f;desc=\"1 query\", render;dur=%.1f, total;dur=%.1f",
                        ms(start, t0), ms(t0, t1), ms(t1, t2), ms(start, t2)));
                    h.set("traceparent", "00-" + traceId + "-" + spanId + "-01");
                    ex.sendResponseHeaders(200, body.length);
                    try (var out = ex.getResponseBody()) { out.write(body); }
                }
            } catch (SQLException e) {
                ex.sendResponseHeaders(500, -1);
                ex.close();
            }
        });
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
    }

    static double ms(long from, long to) { return (to - from) / 1e6; }
}
```

Run it with HikariCP and `slf4j-api` in `lib`: `java -cp "lib/*" PooledTimedServer.java`.

Five requests in a row, on a laptop:

```
Server-timing: conn;dur=4.4, db;dur=7.8;desc="1 query", render;dur=0.5, total;dur=12.6
Server-timing: conn;dur=0.0, db;dur=1.2;desc="1 query", render;dur=0.1, total;dur=1.4
Server-timing: conn;dur=0.1, db;dur=0.5;desc="1 query", render;dur=0.1, total;dur=0.7
Server-timing: conn;dur=0.0, db;dur=0.4;desc="1 query", render;dur=0.1, total;dur=0.7
Server-timing: conn;dur=0.0, db;dur=0.6;desc="1 query", render;dur=0.1, total;dur=0.7
```

The first request is cold: the pool is still connecting, and the JIT hasn't compiled anything yet. After that, `conn` is essentially zero, and the total fell from about 5 ms to under 1 ms, with the query unchanged. The header pointed at the right fix before anyone opened a profiler.

In DevTools, the Timing tab lists the `Server-Timing` entries under the browser's own phases ("Waiting for server response" is the TTFB), so you can see directly how much of the wait the server explains.
