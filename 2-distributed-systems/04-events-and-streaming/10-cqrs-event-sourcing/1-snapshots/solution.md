```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;

public class Snapshots {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");

    record State(long balance, int version) {}

    // Replay events after a given version on top of a starting state.
    static State replay(Connection db, String stream, State from) throws SQLException {
        var q = db.prepareStatement(
                "SELECT type, cents FROM events WHERE stream_id = ? AND version > ? ORDER BY version");
        q.setString(1, stream);
        q.setInt(2, from.version());
        State s = from;
        try (var rs = q.executeQuery()) {
            while (rs.next()) {
                long cents = rs.getString(1).equals("Deposited") ? rs.getLong(2) : -rs.getLong(2);
                s = new State(s.balance() + cents, s.version() + 1);
            }
        }
        return s;
    }

    static State loadWithSnapshot(Connection db, String stream) throws SQLException {
        var q = db.prepareStatement(
                "SELECT balance, version FROM snapshots WHERE stream_id = ? ORDER BY version DESC LIMIT 1");
        q.setString(1, stream);
        State start = new State(0, 0);
        try (var rs = q.executeQuery()) {
            if (rs.next()) start = new State(rs.getLong(1), rs.getInt(2));
        }
        return replay(db, stream, start);
    }

    static double timeMillis(Connection db, boolean useSnapshot) throws SQLException {
        long best = Long.MAX_VALUE;
        for (int i = 0; i < 20; i++) {                       // best of 20, after warm-up
            long t = System.nanoTime();
            State s = useSnapshot ? loadWithSnapshot(db, "account-9") : replay(db, "account-9", new State(0, 0));
            best = Math.min(best, System.nanoTime() - t);
            if (s.version() != 10_050) throw new IllegalStateException("wrong version " + s);
        }
        return best / 1e6;
    }

    public static void main(String[] args) throws Exception {
        try (Connection db = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            db.createStatement().execute("""
                    DROP TABLE IF EXISTS events, snapshots;
                    CREATE TABLE events (stream_id text NOT NULL, version int NOT NULL, type text NOT NULL,
                                         cents bigint NOT NULL, PRIMARY KEY (stream_id, version));
                    CREATE TABLE snapshots (stream_id text NOT NULL, version int NOT NULL, balance bigint NOT NULL,
                                            PRIMARY KEY (stream_id, version));
                    INSERT INTO events
                    SELECT 'account-9', v, CASE WHEN v % 3 = 0 THEN 'Withdrew' ELSE 'Deposited' END, 100
                      FROM generate_series(1, 10050) v;""");

            // A snapshot every 100 events, as a writer would take them while appending.
            State s = new State(0, 0);
            var save = db.prepareStatement("INSERT INTO snapshots VALUES ('account-9', ?, ?)");
            for (int upTo = 100; upTo <= 10_000; upTo += 100) {
                var q = db.prepareStatement(
                        "SELECT type, cents FROM events WHERE stream_id = 'account-9' AND version > ? AND version <= ? ORDER BY version");
                q.setInt(1, s.version());
                q.setInt(2, upTo);
                try (var rs = q.executeQuery()) {
                    while (rs.next()) {
                        long cents = rs.getString(1).equals("Deposited") ? rs.getLong(2) : -rs.getLong(2);
                        s = new State(s.balance() + cents, s.version() + 1);
                    }
                }
                save.setInt(1, s.version());
                save.setLong(2, s.balance());
                save.executeUpdate();
            }

            System.out.println("full replay:   " + replay(db, "account-9", new State(0, 0)));
            System.out.println("with snapshot: " + loadWithSnapshot(db, "account-9"));
            System.out.printf("load time, full replay of 10,050 events: %.2f ms%n", timeMillis(db, false));
            System.out.printf("load time, snapshot + 50-event tail:     %.2f ms%n", timeMillis(db, true));
        }
    }
}
```

On a laptop, a typical run:

```
full replay:   State[balance=335000, version=10050]
with snapshot: State[balance=335000, version=10050]
load time, full replay of 10,050 events: 1.75 ms
load time, snapshot + 50-event tail:     0.20 ms
```

Both paths agree, which is the first thing to test. Loading from the snapshot is about nine times faster here, and the gap grows with the stream: a full replay is proportional to the number of events, a snapshot load to the tail since the last snapshot. With Postgres on the same machine, 10,000 small rows replay in under 2 ms, so for short streams snapshots may not be worth it; measure before adding them.

The new problem: a snapshot is a **cached result of `apply`**. If you fix a bug in `apply`, or an upcaster changes how old events are interpreted, every existing snapshot is wrong, and loads that start from a snapshot silently disagree with full replays. Version your snapshots with the version of the `apply` logic that produced them, and throw them away (rebuild from events) when that changes. The events are the truth; snapshots are disposable. Raft's snapshots in [Persistence and snapshots](info:persistence-snapshots) follow the same rule.
