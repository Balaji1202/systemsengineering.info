```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.*;
import java.util.concurrent.ThreadLocalRandom;

public class DurableSaga {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");
    static final List<String> STEPS = List.of("reserve", "charge", "ship");

    // Idempotent services: they survive orchestrator crashes, like real remote services.
    static final Map<String, Set<String>> done = new HashMap<>();
    static final Map<String, Integer> applied = new HashMap<>();
    static int calls = 0;

    static void call(String step, String key) {
        calls++;
        if (done.computeIfAbsent(step, s -> new HashSet<>()).add(key)) applied.merge(step, 1, Integer::sum);
    }

    static class Crash extends RuntimeException {}

    static void maybeCrash() {
        if (ThreadLocalRandom.current().nextDouble() < 0.1) throw new Crash();
    }

    // Drive every unfinished saga forward. Its progress lives in the database, not in memory.
    static void orchestrate(Connection db) throws SQLException {
        var pending = new ArrayList<long[]>();
        try (var rs = db.createStatement().executeQuery(
                "SELECT id, next_step FROM sagas WHERE status = 'running' ORDER BY id")) {
            while (rs.next()) pending.add(new long[]{rs.getLong(1), rs.getLong(2)});
        }
        var advance = db.prepareStatement("""
                UPDATE sagas SET next_step = ?, status = CASE WHEN ? >= ? THEN 'completed' ELSE 'running' END
                 WHERE id = ? AND next_step = ?""");
        for (long[] saga : pending) {
            long id = saga[0];
            for (int i = (int) saga[1]; i < STEPS.size(); i++) {
                maybeCrash();                                         // before the call
                call(STEPS.get(i), "saga-" + id + ":" + STEPS.get(i));
                maybeCrash();                                         // after the call, before recording it
                advance.setInt(1, i + 1);
                advance.setInt(2, i + 1);
                advance.setInt(3, STEPS.size());
                advance.setLong(4, id);
                advance.setInt(5, i);
                advance.executeUpdate();                              // auto-commit: one step recorded
            }
        }
    }

    public static void main(String[] args) throws Exception {
        try (Connection db = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            db.createStatement().execute("""
                    DROP TABLE IF EXISTS sagas;
                    CREATE TABLE sagas (id bigint PRIMARY KEY, next_step int NOT NULL DEFAULT 0,
                                        status text NOT NULL DEFAULT 'running');
                    INSERT INTO sagas (id) SELECT generate_series(1, 100);""");
            int crashes = 0;
            while (true) {
                try {
                    orchestrate(db);
                    break;
                } catch (Crash c) {
                    crashes++;                                        // "restart the orchestrator"
                }
            }
            var rs = db.createStatement().executeQuery("SELECT count(*) FROM sagas WHERE status = 'completed'");
            rs.next();
            System.out.println("orchestrator crashes: " + crashes);
            System.out.println("completed sagas: " + rs.getInt(1) + ", service calls made: " + calls);
            System.out.println("effects applied per step: " + new TreeMap<>(applied));
        }
    }
}
```

A typical run:

```
orchestrator crashes: 79
completed sagas: 100, service calls made: 341
effects applied per step: {charge=100, reserve=100, ship=100}
```

341 calls for 300 steps: 41 were repeats after a crash between a call and its recording. Each repeat carried the same key, so the service did nothing the second time.

Two details make it safe:

- **Record after the call, and make the call idempotent.** A crash between them is unavoidable; it's harmless only because the retry is recognized.
- **The `WHERE next_step = ?` condition** makes the update a compare-and-set: if two orchestrator instances ever ran the same saga, only one could advance a step. It's [optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html) on the saga row.

A production version also persists **which compensations are pending**, so a crash during compensation resumes the undo, and claims sagas with `FOR UPDATE SKIP LOCKED` so several orchestrator instances can share the work, as the outbox relay did.
