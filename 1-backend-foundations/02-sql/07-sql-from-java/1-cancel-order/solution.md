The status check goes into the `UPDATE` itself, and the affected-row count says whether it applied:

```java
import java.sql.*;

public class CancelOrder {

    static Connection connect() throws SQLException {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");
        return DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"));
    }

    static void cancelOrder(Connection conn, long orderId) throws SQLException {
        conn.setAutoCommit(false);
        try {
            try (PreparedStatement stmt = conn.prepareStatement("""
                    UPDATE orders SET status = 'cancelled'
                    WHERE id = ? AND status IN ('pending', 'paid')""")) {
                stmt.setLong(1, orderId);
                if (stmt.executeUpdate() != 1) {
                    throw new SQLException("Order " + orderId + " can't be cancelled");
                }
            }
            int refunded;
            try (PreparedStatement stmt = conn.prepareStatement("""
                    UPDATE payments SET status = 'refunded'
                    WHERE order_id = ? AND status = 'captured'""")) {
                stmt.setLong(1, orderId);
                refunded = stmt.executeUpdate();
            }
            conn.commit();
            System.out.println("Cancelled order " + orderId + ", refunded " + refunded + " payment(s)");
        } catch (SQLException e) {
            conn.rollback();
            throw e;
        } finally {
            conn.setAutoCommit(true);
        }
    }

    public static void main(String[] args) throws SQLException {
        try (Connection conn = connect()) {
            for (long id : new long[] {2, 1}) {
                try {
                    cancelOrder(conn, id);
                } catch (SQLException e) {
                    System.out.println("Failed: " + e.getMessage());
                }
            }
        }
    }
}
```

```
Cancelled order 2, refunded 1 payment(s)
Failed: Order 1 can't be cancelled
```

Points to notice:

- **The rule is checked by the `UPDATE`, not by a separate `SELECT`.** Reading the status first and then updating would leave a gap in which another request could ship the order. `UPDATE ... WHERE id = ? AND status IN ('pending', 'paid')` checks and changes in one statement, and the count tells you whether it matched. [Isolation levels](info:isolation) explains why the read-then-write version is racy even inside a transaction.
- **Zero refunded payments isn't an error.** A pending order has nothing captured, so `refunded` can be 0.
- **Rollback covers both statements.** For order 1, the exception is thrown before the payments are touched, but the `rollback()` would also undo the payment update if a later step failed.

Check the result in psql:

```sql
SELECT o.status, p.status FROM orders o JOIN payments p ON p.order_id = o.id WHERE o.id = 2;
```

```
  status   |  status
-----------+----------
 cancelled | refunded
(1 row)
```

Marking a payment `refunded` in your database doesn't return any money: a real system would also call the payment provider. That call must happen **outside** the transaction, and safely retryable, which is the subject of [Reliability patterns](info:reliability-patterns). Run `shop.sql` again to restore the data.
