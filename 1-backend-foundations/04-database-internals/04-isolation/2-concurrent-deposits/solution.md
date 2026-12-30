```java
import java.sql.*;
import java.util.concurrent.*;

public class Deposits {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/internals");

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // Read the balance into Java, add, write it back: the lost-update bug.
    static void readModifyWrite(long amount) throws SQLException {
        try (var c = connect()) {
            c.setAutoCommit(false);
            long balance;
            try (var rs = c.createStatement().executeQuery("SELECT balance FROM accounts WHERE id = 2")) {
                rs.next();
                balance = rs.getLong(1);
            }
            try (var ps = c.prepareStatement("UPDATE accounts SET balance = ? WHERE id = 2")) {
                ps.setLong(1, balance + amount);
                ps.executeUpdate();
            }
            c.commit();
        }
    }

    // Let the database do the arithmetic on the current value.
    static void atomic(long amount) throws SQLException {
        try (var c = connect();
             var ps = c.prepareStatement("UPDATE accounts SET balance = balance + ? WHERE id = 2")) {
            ps.setLong(1, amount);
            ps.executeUpdate();
        }
    }

    interface Deposit {
        void run(long amount) throws SQLException;
    }

    static void test(String name, Deposit deposit) throws Exception {
        try (var c = connect()) {
            c.createStatement().execute("UPDATE accounts SET balance = 10000 WHERE id = 2");
        }
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < 20; i++) {
                pool.submit(() -> { deposit.run(100); return null; });
            }
        }
        try (var c = connect();
             var rs = c.createStatement().executeQuery("SELECT balance FROM accounts WHERE id = 2")) {
            rs.next();
            long balance = rs.getLong(1);
            System.out.printf("%-18s balance %d (expected 12000), lost deposits: %d%n",
                    name, balance, (12000 - balance) / 100);
        }
    }

    public static void main(String[] args) throws Exception {
        for (int run = 0; run < 3; run++) {
            test("read-modify-write", Deposits::readModifyWrite);
        }
        test("atomic update", Deposits::atomic);
    }
}
```

A typical run:

```
read-modify-write  balance 10200 (expected 12000), lost deposits: 18
read-modify-write  balance 10200 (expected 12000), lost deposits: 18
read-modify-write  balance 10100 (expected 12000), lost deposits: 19
atomic update      balance 12000 (expected 12000), lost deposits: 0
```

Almost every deposit is lost, and no error is raised anywhere. The 20 threads start nearly together, so most of them read 10000 before any has committed, and each writes 10100.

The atomic version is safe because `UPDATE` takes a row lock on account 2 before changing it. The other 19 `UPDATE`s wait for that lock. When a waiting `UPDATE` at Read Committed gets the lock, Postgres re-reads the latest committed version of the row and evaluates `balance + 100` against *that* value, not the value from its own snapshot. The read and the write happen as one step under the lock, so no deposit can slip in between. The read-modify-write version has the read and the write in separate statements, and nothing holds the row between them.
