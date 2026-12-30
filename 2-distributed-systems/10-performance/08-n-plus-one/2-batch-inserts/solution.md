```java
import java.sql.*;

public class BatchInsert {
    public static void main(String[] args) throws Exception {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/perf");
        try (var conn = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            conn.setAutoCommit(false);
            for (int round = 0; round < 2; round++) {          // round 0 is a warm-up
                time(round, "one INSERT per row", conn, () -> {
                    try (var st = conn.prepareStatement("INSERT INTO order_events (order_id, kind) VALUES (?, ?)")) {
                        for (int i = 0; i < 1_000; i++) {
                            st.setLong(1, i);
                            st.setString(2, "shipped");
                            st.executeUpdate();
                        }
                    }
                });
                time(round, "addBatch/executeBatch", conn, () -> {
                    try (var st = conn.prepareStatement("INSERT INTO order_events (order_id, kind) VALUES (?, ?)")) {
                        for (int i = 0; i < 1_000; i++) {
                            st.setLong(1, i);
                            st.setString(2, "shipped");
                            st.addBatch();
                        }
                        st.executeBatch();
                    }
                });
                time(round, "one multi-row INSERT", conn, () -> {
                    try (var st = conn.prepareStatement("""
                            INSERT INTO order_events (order_id, kind)
                            SELECT unnest(?::bigint[]), 'shipped'""")) {
                        Long[] ids = new Long[1_000];
                        for (int i = 0; i < ids.length; i++) ids[i] = (long) i;
                        st.setArray(1, conn.createArrayOf("bigint", ids));
                        st.executeUpdate();
                    }
                });
            }
        }
    }

    interface Work { void run() throws SQLException; }

    static void time(int round, String name, Connection conn, Work w) throws SQLException {
        long t0 = System.nanoTime();
        w.run();
        conn.commit();
        if (round > 0) System.out.printf("%-22s %8.1f ms%n", name, (System.nanoTime() - t0) / 1e6);
    }
}
```

Typical runs on a laptop, directly and through the proxy (`DB_URL=jdbc:postgresql://localhost:56011/perf`):

```
                         local      +1 ms
one INSERT per row      48.9 ms   1903.2 ms
addBatch/executeBatch    3.1 ms     26.0 ms
one multi-row INSERT     1.4 ms     11.1 ms
```

Row by row costs 1,000 round trips, so 1 ms of network turns 49 ms into almost 2 seconds. `executeBatch` lets the driver send many statements without waiting for each reply, so it pays only a handful of round trips. The single statement that unnests an array is one round trip with one plan.

For very large loads, Postgres's `COPY` (through the driver's `CopyManager`) is faster still. The PostgreSQL driver also has a `reWriteBatchedInserts=true` connection option that turns a batch of single-row inserts into multi-row ones.
