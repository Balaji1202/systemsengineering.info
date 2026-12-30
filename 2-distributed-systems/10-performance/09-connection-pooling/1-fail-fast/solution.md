Two requests get a connection immediately and finish after about a second. The third waits for a free connection, gives up after 250 ms, and gets an `SQLTransientConnectionException`.

```java
import com.zaxxer.hikari.*;
import java.sql.*;
import java.util.concurrent.*;

public class AcquireTimeout {
    public static void main(String[] args) throws Exception {
        var config = new HikariConfig();
        config.setJdbcUrl(System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5434/postgres"));
        config.setUsername("postgres");
        config.setPassword(System.getenv("PGPASSWORD"));
        config.setMaximumPoolSize(2);
        config.setConnectionTimeout(250);              // fail fast instead of queuing for 30 s
        try (var ds = new HikariDataSource(config);
             var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 1; i <= 3; i++) {
                int request = i;
                pool.submit(() -> {
                    long t0 = System.nanoTime();
                    try (var conn = ds.getConnection()) {
                        conn.createStatement().execute("SELECT pg_sleep(1)");
                        System.out.printf("request %d done after %d ms%n", request, (System.nanoTime() - t0) / 1_000_000);
                    } catch (SQLException e) {
                        System.out.printf("request %d failed after %d ms: %s%n",
                            request, (System.nanoTime() - t0) / 1_000_000, e.getMessage());
                    }
                });
            }
        }
    }
}
```

```
request 3 failed after 266 ms: HikariPool-1 - Connection is not available, request timed out after 261ms (total=2, active=2, idle=0, waiting=0)
request 1 done after 1004 ms
request 2 done after 1009 ms
```

(Which request number fails varies from run to run.) The message includes the pool's state, which is exactly what you want in a log during an incident.

With the 30-second default, during an overload every request that can't get a connection waits up to 30 seconds. Clients usually time out long before that and retry, adding more requests to the queue, while the waiting requests hold threads and memory. A short acquire timeout turns overload into fast, clear errors (which you can map to `503`) and keeps the service responsive for the requests it can serve.
