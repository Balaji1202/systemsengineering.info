Use `FOR UPDATE NOWAIT` and recognize its SQLSTATE, `55P03` (`lock_not_available`):

```java
import java.sql.*;

public class Busy {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/internals");

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // Starts editing an account: locks it, or reports that someone else is editing it.
    static String startEdit(Connection c, int id) throws SQLException {
        c.setAutoCommit(false);
        try (var ps = c.prepareStatement("SELECT owner FROM accounts WHERE id = ? FOR UPDATE NOWAIT")) {
            ps.setInt(1, id);
            try (var rs = ps.executeQuery()) {
                rs.next();
                return "editing " + rs.getString(1);
            }
        } catch (SQLException e) {
            c.rollback();
            if ("55P03".equals(e.getSQLState())) {      // lock_not_available
                return "busy: someone else is editing account " + id;
            }
            throw e;
        }
    }

    public static void main(String[] args) throws SQLException {
        try (var first = connect(); var second = connect()) {
            System.out.println("first:  " + startEdit(first, 3));
            System.out.println("second: " + startEdit(second, 3));
            first.commit();                               // the first editor finishes
            System.out.println("second: " + startEdit(second, 3));
            second.commit();
        }
    }
}
```

```
first:  editing customer3
second: busy: someone else is editing account 3
second: editing customer3
```

The `rollback()` matters: after any error, a Postgres transaction refuses further statements until it's rolled back. If "immediately" is too strict, `SET LOCAL lock_timeout = '500ms'` before the `SELECT ... FOR UPDATE` gives the other editor half a second to finish and fails with the same `55P03` after that.
