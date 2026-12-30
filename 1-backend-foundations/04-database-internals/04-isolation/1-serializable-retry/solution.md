```java
import java.sql.*;
import java.util.concurrent.*;

public class OnCall {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/internals");

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    interface Work<T> {
        T run(Connection c) throws SQLException;
    }

    // Runs `work` in a SERIALIZABLE transaction, retrying serialization failures and deadlocks.
    static <T> T serializable(Work<T> work) throws SQLException, InterruptedException {
        for (int attempt = 1; ; attempt++) {
            try (var c = connect()) {
                c.setAutoCommit(false);
                c.setTransactionIsolation(Connection.TRANSACTION_SERIALIZABLE);
                try {
                    T result = work.run(c);
                    c.commit();
                    return result;
                } catch (SQLException e) {
                    c.rollback();
                    boolean retryable = "40001".equals(e.getSQLState()) || "40P01".equals(e.getSQLState());
                    if (!retryable || attempt == 5) {
                        throw e;
                    }
                    System.out.println("  retrying after " + e.getSQLState() + " (attempt " + attempt + ")");
                    Thread.sleep(ThreadLocalRandom.current().nextLong(10, 50L * attempt));
                }
            }
        }
    }

    // Leaves the rotation only if someone else stays on call.
    static String goOffCall(String engineer, CyclicBarrier bothChecked) throws Exception {
        return serializable(c -> {
            int onCall;
            try (var rs = c.createStatement().executeQuery("SELECT count(*) FROM on_call WHERE on_call")) {
                rs.next();
                onCall = rs.getInt(1);
            }
            try {
                bothChecked.await(1, TimeUnit.SECONDS);   // make the first attempts overlap
            } catch (Exception ignored) {
            }
            if (onCall < 2) {
                return engineer + " must stay on call";
            }
            try (var ps = c.prepareStatement("UPDATE on_call SET on_call = false WHERE engineer = ?")) {
                ps.setString(1, engineer);
                ps.executeUpdate();
            }
            return engineer + " went off call";
        });
    }

    public static void main(String[] args) throws Exception {
        try (var c = connect()) {
            c.createStatement().execute("UPDATE on_call SET on_call = true");
        }
        var barrier = new CyclicBarrier(2);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            var asha = pool.submit(() -> goOffCall("asha", barrier));
            var ravi = pool.submit(() -> goOffCall("ravi", barrier));
            System.out.println(asha.get());
            System.out.println(ravi.get());
        }
    }
}
```

The barrier only makes the race happen reliably for the demonstration: both transactions count before either updates. A typical run:

```
asha went off call
  retrying after 40001 (attempt 1)
ravi must stay on call
```

Points worth checking in your version:

- **Retry the whole transaction**, starting with a new transaction and the first read. Retrying only the failed statement would reuse the stale count.
- **A fresh connection or a rolled-back one** for each attempt. After an error, a Postgres transaction accepts no more statements until it's rolled back.
- **Bounded attempts with random delays**, so two transactions that keep colliding don't retry in lockstep forever.
- **Only retry what's retryable.** A constraint violation (`23xxx`) or a syntax error will fail the same way every time.
- **No side effects inside `work`** that can't be repeated: don't send an email or call a payment API in there, since the code may run several times.

In Spring, the same idea is usually a retry around the `@Transactional` method (for example with Spring Retry), never inside it: the retry must start a new transaction.
