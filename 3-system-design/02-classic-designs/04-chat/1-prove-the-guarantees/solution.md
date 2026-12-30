Read the password from the environment (`PGPASSWORD`). The full program:

```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.UUID;
import java.util.concurrent.Executors;

public class ChatSend {
    static final String URL = "jdbc:postgresql://localhost:55432/w12?currentSchema=a";

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // Stores the message once and returns its sequence number.
    // A retry with the same clientMsgId returns the original seq.
    static long send(Connection db, long conversationId, UUID clientMsgId,
                     long senderId, String body) throws SQLException {
        db.setAutoCommit(false);
        try {
            long lastSeq;
            try (var lock = db.prepareStatement(
                    "SELECT last_seq FROM conversations WHERE id = ? FOR UPDATE")) {
                lock.setLong(1, conversationId);
                var rs = lock.executeQuery();
                rs.next();
                lastSeq = rs.getLong(1);
            }
            try (var existing = db.prepareStatement(
                    "SELECT seq FROM messages WHERE conversation_id = ? AND client_msg_id = ?")) {
                existing.setLong(1, conversationId);
                existing.setObject(2, clientMsgId);
                var rs = existing.executeQuery();
                if (rs.next()) {                      // a retry: same answer as before
                    db.commit();
                    return rs.getLong(1);
                }
            }
            long seq = lastSeq + 1;
            try (var insert = db.prepareStatement("""
                    INSERT INTO messages (conversation_id, seq, client_msg_id, sender_id, body)
                    VALUES (?, ?, ?, ?, ?)""");
                 var bump = db.prepareStatement(
                    "UPDATE conversations SET last_seq = ? WHERE id = ?")) {
                insert.setLong(1, conversationId);
                insert.setLong(2, seq);
                insert.setObject(3, clientMsgId);
                insert.setLong(4, senderId);
                insert.setString(5, body);
                insert.executeUpdate();
                bump.setLong(1, seq);
                bump.setLong(2, conversationId);
                bump.executeUpdate();
            }
            db.commit();
            return seq;
        } catch (SQLException e) {
            db.rollback();
            throw e;
        }
    }

    public static void main(String[] args) throws Exception {
        try (var db = connect(); var st = db.createStatement()) {
            st.execute("TRUNCATE messages, conversations");
            st.execute("INSERT INTO conversations (id) VALUES (1)");
        }
        // 8 senders, 100 messages each; every message is sent twice (a retry).
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            var results = new java.util.ArrayList<java.util.concurrent.Future<?>>();
            for (int sender = 1; sender <= 8; sender++) {
                long senderId = sender;
                results.add(pool.submit(() -> {
                    try (var db = connect()) {
                        for (int i = 0; i < 100; i++) {
                            UUID id = UUID.randomUUID();
                            long first = send(db, 1, id, senderId, "msg " + i);
                            long retry = send(db, 1, id, senderId, "msg " + i);
                            if (first != retry) throw new AssertionError("retry got new seq");
                        }
                    }
                    return null;
                }));
            }
            for (var result : results) result.get();      // rethrows any failure
        }
        try (var db = connect(); var st = db.createStatement()) {
            var rs = st.executeQuery(
                    "SELECT count(*), min(seq), max(seq), count(DISTINCT client_msg_id) FROM messages");
            rs.next();
            System.out.printf("rows %d, seq %d..%d, distinct client ids %d%n",
                    rs.getLong(1), rs.getLong(2), rs.getLong(3), rs.getLong(4));
        }
    }
}
```

```bash
PGPASSWORD=... java -cp postgresql-42.7.15.jar ChatSend.java
```

```
rows 800, seq 1..800, distinct client ids 800
```

Note `result.get()` at the end: a task submitted to an executor that throws doesn't print anything by itself. Without collecting the futures, a failed assertion would vanish silently and the test would look green.

**Without `FOR UPDATE`**, two transactions can both read `last_seq = 41`, both compute 42, and both try to insert `(1, 42)`. One of them fails with a duplicate-key error on the primary key, so the test crashes with an exception (under concurrency you'll see it almost immediately). The primary key still protects the data, which is the point of having it, but the sends fail instead of being serialized. The row lock is what turns "concurrent senders" into "one writer at a time per conversation"; [Locks and deadlocks](info:locks-deadlocks) covers the alternatives (for example, a conditional `UPDATE conversations SET last_seq = last_seq + 1 ... RETURNING last_seq`, which takes the same lock implicitly).
