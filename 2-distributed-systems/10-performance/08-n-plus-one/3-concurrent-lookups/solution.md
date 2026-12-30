Prediction: sequential is the **sum**, about 100 ms plus overhead; concurrent is the **maximum**, about 50 ms plus overhead.

A JDBC connection can run only one statement at a time, so each concurrent lookup needs its own connection. Here each query opens one for simplicity; a real service borrows them from its pool ([Connection pooling](info:connection-pooling)).

```java
import java.sql.*;
import java.util.concurrent.*;

public class Concurrent {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/perf");

    static String query(String name, double seconds) throws SQLException {
        try (var conn = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
             var st = conn.prepareStatement("SELECT ?, pg_sleep(?)")) {
            st.setString(1, name);
            st.setDouble(2, seconds);
            var rs = st.executeQuery();
            rs.next();
            return rs.getString(1);
        }
    }

    public static void main(String[] args) throws Exception {
        query("warm-up", 0);
        long t0 = System.nanoTime();
        String page = query("profile", 0.02) + query("cart", 0.03) + query("recs", 0.05);
        System.out.printf("sequential  %5.0f ms  %s%n", (System.nanoTime() - t0) / 1e6, page);

        t0 = System.nanoTime();
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            Future<String> profile = pool.submit(() -> query("profile", 0.02));
            Future<String> cart = pool.submit(() -> query("cart", 0.03));
            Future<String> recs = pool.submit(() -> query("recs", 0.05));
            page = profile.get() + cart.get() + recs.get();
        }
        System.out.printf("concurrent  %5.0f ms  %s%n", (System.nanoTime() - t0) / 1e6, page);
    }
}
```

A typical run:

```
sequential    118 ms  profilecartrecs
concurrent     59 ms  profilecartrecs
```

The extra 10 to 20 ms over the prediction is opening a connection per query. Concurrency halves the latency here, but it isn't free: the page now holds three connections at once instead of one, which matters when you size pools. [Structured concurrency](https://balaji1202.github.io/java.info/structured-concurrency.html) on java.info shows a tidier way to run and cancel such subtasks together.
