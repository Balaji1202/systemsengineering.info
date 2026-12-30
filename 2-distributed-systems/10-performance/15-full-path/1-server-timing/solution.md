Create the pool once, when the class loads, and borrow from it in the handler. Only these parts change:

```java
import com.zaxxer.hikari.*;

public class PooledTimedServer {
    static final HikariDataSource POOL = pool();

    static HikariDataSource pool() {
        var config = new HikariConfig();
        config.setJdbcUrl("jdbc:postgresql://localhost:55432/w11");
        config.setUsername("postgres");
        config.setPassword(System.getenv("PGPASSWORD"));
        config.setMaximumPoolSize(4);
        return new HikariDataSource(config);
    }

    // in the handler:
    //     try (var conn = POOL.getConnection()) {          // borrowed, not opened
    // everything else as in TimedServer
}
```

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
