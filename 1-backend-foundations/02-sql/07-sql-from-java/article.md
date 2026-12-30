# SQL from Java

You've been typing SQL into psql. A service sends the same SQL from code, thousands of times a second, with values that come from users. That changes what matters: how values get into a query safely, how rows and `NULL`s map to Java types, how many round trips a piece of work takes, and what happens when it fails halfway.

java.info's [JDBC](https://balaji1202.github.io/java.info/jdbc.html) article introduces `Connection`, `PreparedStatement`, and `ResultSet`, and why placeholders prevent SQL injection. [Transactions](https://balaji1202.github.io/java.info/transactions.html) shows Spring's `@Transactional`. This article stays at the plain JDBC level underneath them, where you can see exactly what reaches the database: mapping results, transactions with `commit` and `rollback`, and batching, with a measurement of what batching is worth. It uses the shop database from [SELECT basics](info:select-basics).

## The driver

JDBC is an API in the JDK; the PostgreSQL **driver** implements it. In a Maven project, add:

```xml
<dependency>
    <groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId>
    <version>42.7.15</version>
</dependency>
```

For the single-file examples here, put the jar in a `lib` folder in your working folder. Maven can fetch it for you:

```bash
mvn dependency:copy -Dartifact=org.postgresql:postgresql:42.7.15 -DoutputDirectory=lib
```

and run each example with the jar on the class path:

```bash
java -cp lib/postgresql-42.7.15.jar OrderHistory.java
```

Every example connects the same way. The password comes from the `PGPASSWORD` variable you set up in [Setup](info:setup), never from the source:

```java
static Connection connect() throws SQLException {
    String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");
    return DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"));
}
```

If you published PostgreSQL on a different port in [Setup](info:setup#when-it-doesnt-work), set the `DB_URL` variable instead of editing every example: `export DB_URL=jdbc:postgresql://localhost:55432/shop`.

`DriverManager` opens a brand-new database connection on every call, which takes several milliseconds and a new server process. That's fine for these scripts; a service uses a [connection pool](https://balaji1202.github.io/java.info/connection-pool.html) instead, and [Connection pooling](info:connection-pooling) looks at sizing one.

## Reading rows into records

A query that you'd write in psql goes into a `PreparedStatement` with `?` for each value. Here's a customer's order history, with each order's total computed by the database, mapped into a record:

```java
import java.math.BigDecimal;
import java.sql.*;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;

public class OrderHistory {

    record OrderSummary(long id, String status, OffsetDateTime createdAt,
                        BigDecimal total, String city) { }

    static Connection connect() throws SQLException {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");
        return DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"));
    }

    static List<OrderSummary> history(Connection conn, String email) throws SQLException {
        String sql = """
                SELECT o.id, o.status, o.created_at, c.city,
                       sum(i.quantity * i.unit_price) AS total
                FROM customers c
                JOIN orders o      ON o.customer_id = c.id
                JOIN order_items i ON i.order_id = o.id
                WHERE c.email = ?
                GROUP BY o.id, c.city
                ORDER BY o.created_at
                """;
        try (PreparedStatement stmt = conn.prepareStatement(sql)) {
            stmt.setString(1, email);
            try (ResultSet rs = stmt.executeQuery()) {
                List<OrderSummary> result = new ArrayList<>();
                while (rs.next()) {
                    result.add(new OrderSummary(
                            rs.getLong("id"),
                            rs.getString("status"),
                            rs.getObject("created_at", OffsetDateTime.class),
                            rs.getBigDecimal("total"),
                            rs.getString("city")));          // null when the column is NULL
                }
                return result;
            }
        }
    }

    public static void main(String[] args) throws SQLException {
        try (Connection conn = connect()) {
            for (String email : List.of("maya@example.com", "tom@example.com")) {
                for (OrderSummary order : history(conn, email)) {
                    System.out.println(order);
                }
            }
        }
    }
}
```

```
OrderSummary[id=1, status=shipped, createdAt=2026-03-02T11:00Z, total=318.00, city=Portland]
OrderSummary[id=2, status=paid, createdAt=2026-04-11T16:30Z, total=79.00, city=Portland]
OrderSummary[id=10, status=shipped, createdAt=2026-05-03T12:15Z, total=609.00, city=Portland]
OrderSummary[id=6, status=pending, createdAt=2026-04-20T10:00Z, total=189.00, city=null]
```

Notice what's done where. The join and the sum run in the database, which sends back four small rows. Fetching all orders and all items and adding them up in Java would move far more data and repeat work the database does better. A good rule: let SQL filter, join, and aggregate; let Java decide what to do with the answer.

A text block (`"""`) keeps the SQL readable, exactly as you'd write it in psql.

### Mapping types

The types from [Schema design](info:schema-design#choosing-column-types) map to Java like this:

| PostgreSQL | Read with | Java type |
|---|---|---|
| `bigint` | `getLong` | `long` |
| `integer` | `getInt` | `int` |
| `text` | `getString` | `String` |
| `numeric` | `getBigDecimal` | `BigDecimal` |
| `timestamptz` | `getObject(col, OffsetDateTime.class)` | `OffsetDateTime` |
| `boolean` | `getBoolean` | `boolean` |

For `timestamptz`, use `getObject` with `OffsetDateTime`, not the old `getTimestamp`, which returns the legacy `java.sql.Timestamp` and applies the JVM's default time zone. The PostgreSQL driver returns `timestamptz` values in UTC, hence the `Z` in the output.

### NULL and primitive types

`getString` and `getBigDecimal` return `null` for a SQL `NULL`, as Tom's city shows. The primitive getters can't: they return `0` or `false`. `referred_by` is a nullable `bigint`:

```java
long primitive = rs.getLong("referred_by");               // 0 for NULL
Long boxed = rs.getObject("referred_by", Long.class);     // null for NULL
```

For Maya, who wasn't referred, and Ravi, who was:

```
Maya Chen: 0 / null
Ravi Kumar: 1 / 1
```

```warn header="getLong and getInt turn NULL into 0"
For a nullable numeric column, `getLong` silently returns `0`, a value indistinguishable from a real zero (and here, from a plausible id). Read nullable columns with `getObject(column, Long.class)` and friends, or call `rs.wasNull()` right after the primitive getter.
```

## Transactions in plain JDBC

Placing an order is several statements: insert the order, insert its items, record the payment. They must all happen or none: an order with items but no payment, or a payment for an order with no items, is a corrupt state. In Spring, `@Transactional` handles this ([Transactions](https://balaji1202.github.io/java.info/transactions.html)). Underneath, it's three calls on the `Connection`.

By default a JDBC connection is in **autocommit** mode: every statement is its own transaction, committed as soon as it finishes. `setAutoCommit(false)` starts a transaction that lasts until you call `commit()` or `rollback()`:

```java
import java.math.BigDecimal;
import java.sql.*;
import java.util.Map;

public class PlaceOrder {

    static Connection connect() throws SQLException {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");
        return DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"));
    }

    /** Creates a paid order for the given SKUs and quantities. All or nothing. */
    static long placeOrder(Connection conn, long customerId, Map<String, Integer> items,
                           String method) throws SQLException {
        conn.setAutoCommit(false);                      // start a transaction
        try {
            long orderId;
            try (PreparedStatement stmt = conn.prepareStatement("""
                    INSERT INTO orders (customer_id, status, created_at)
                    VALUES (?, 'paid', now())
                    RETURNING id""")) {
                stmt.setLong(1, customerId);
                try (ResultSet rs = stmt.executeQuery()) {
                    rs.next();
                    orderId = rs.getLong(1);
                }
            }

            try (PreparedStatement stmt = conn.prepareStatement("""
                    INSERT INTO order_items (order_id, product_id, quantity, unit_price)
                    SELECT ?, id, ?, price FROM products WHERE sku = ?""")) {
                for (var item : items.entrySet()) {
                    stmt.setLong(1, orderId);
                    stmt.setInt(2, item.getValue());
                    stmt.setString(3, item.getKey());
                    if (stmt.executeUpdate() != 1) {
                        throw new SQLException("Unknown SKU: " + item.getKey());
                    }
                }
            }

            BigDecimal total;
            try (PreparedStatement stmt = conn.prepareStatement("""
                    INSERT INTO payments (order_id, amount, method, status, paid_at)
                    SELECT order_id, sum(quantity * unit_price), ?, 'captured', now()
                    FROM order_items WHERE order_id = ?
                    GROUP BY order_id
                    RETURNING amount""")) {
                stmt.setString(1, method);
                stmt.setLong(2, orderId);
                try (ResultSet rs = stmt.executeQuery()) {
                    rs.next();
                    total = rs.getBigDecimal(1);
                }
            }

            conn.commit();
            System.out.println("Order " + orderId + " paid: " + total);
            return orderId;
        } catch (SQLException e) {
            conn.rollback();                            // undo every statement above
            throw e;
        } finally {
            conn.setAutoCommit(true);
        }
    }

    public static void main(String[] args) throws SQLException {
        try (Connection conn = connect()) {
            placeOrder(conn, 6, Map.of("TEX-002", 1, "DEC-001", 2), "card");
            try {
                placeOrder(conn, 6, Map.of("FUR-001", 1, "FUR-999", 1), "card");
            } catch (SQLException e) {
                System.out.println("Failed: " + e.getMessage());
            }
            try (Statement stmt = conn.createStatement();
                 ResultSet rs = stmt.executeQuery(
                         "SELECT count(*) FROM orders WHERE customer_id = 6")) {
                rs.next();
                System.out.println("Orders for customer 6: " + rs.getLong(1));
            }
        }
    }
}
```

On a freshly loaded database:

```
Order 11 paid: 285.00
Failed: Unknown SKU: FUR-999
Orders for customer 6: 1
```

Lucas (customer 6) gets a wool rug and two candle holders. The second order fails on an unknown SKU after its order row, and maybe one item, had already been inserted. `rollback()` undid them, so Lucas has exactly one order, not one complete order and one broken one.

A few details are worth copying:

- **`RETURNING id`** gets the generated key in the same round trip as the insert, using the clause from [SELECT basics](info:select-basics#changing-rows). (JDBC's `getGeneratedKeys()` does the same thing in a database-neutral way.)
- **Prices come from the database.** `INSERT ... SELECT ... FROM products WHERE sku = ?` copies the current price into `unit_price` inside the transaction, so the client can't send its own price, and a SKU that doesn't exist inserts zero rows, which the code checks.
- **The payment amount is computed by SQL** from the items just inserted, so it can't disagree with them.
- **`finally` restores autocommit.** With a pool, this connection goes back to be reused by someone else; leaving it mid-transaction or in manual-commit mode would leak into their work. (Pools reset some of this state, but don't rely on it.)

```warn header="Keep transactions short"
While a transaction is open, it holds a connection and the locks on rows it changed. Other transactions that need those rows wait. Never call a payment provider, send an email, or wait for user input inside one. [Isolation levels](info:isolation) and [Locks and deadlocks](info:locks-deadlocks) explain what concurrent transactions see and when they block each other.
```

A transaction makes the order all or nothing for *this* database. It doesn't make it safe against two requests placing the same order, or against charging a real card and then crashing before `commit`. Those need idempotency keys and the patterns in [Reliability patterns](info:reliability-patterns).

## Batching

Each `executeUpdate` is a **round trip**: the driver sends the statement, waits for the database to run it, and reads the reply. Over a local network that's a fraction of a millisecond; across availability zones, about a millisecond. Inserting 10,000 rows one at a time means 10,000 waits.

**Batching** sends many sets of parameters for the same statement together. Call `addBatch()` instead of `executeUpdate()`, then `executeBatch()` to send them:

```java
try (PreparedStatement stmt = conn.prepareStatement(
        "INSERT INTO products (sku, name, category, price) VALUES (?, ?, 'import', ?)")) {
    for (int i = 0; i < 10_000; i++) {
        stmt.setString(1, "IMP-" + i);
        stmt.setString(2, "Imported item " + i);
        stmt.setBigDecimal(3, new BigDecimal("9.99"));
        stmt.addBatch();
        if ((i + 1) % 1_000 == 0) {
            stmt.executeBatch();                // send 1,000 rows
        }
    }
    stmt.executeBatch();                        // whatever is left
}
```

Sending every 1,000 rows keeps memory bounded on both sides; batch sizes between a few hundred and a few thousand rows usually work well.

The PostgreSQL driver goes one step further if you add `reWriteBatchedInserts=true` to the connection URL: it rewrites a batch of single-row `INSERT`s into multi-row `INSERT ... VALUES (...), (...), ...` statements, which the server processes faster.

How much does it matter? Here are four ways to insert the same 10,000 products, from a small program in which each variant uses a fresh connection and deletes the rows afterwards. This is one typical run on an Apple Silicon laptop, with PostgreSQL 18 in a container on the same machine. Repeated runs varied by up to two times, so read the ratios, not the exact numbers:

```
autocommit, one row at a time      4822 ms
one transaction, row at a time      879 ms
one transaction, batched            119 ms
batched + reWriteBatchedInserts      78 ms
```

Two different effects are at work:

- **Autocommit to one transaction: about 5 times faster.** Each commit must wait until the database has made the change durable on disk, as you'll see in [Crash safety](info:crash-safety). 10,000 commits mean 10,000 such waits; one transaction means one.
- **Row at a time to batched: about 7 times faster again.** That's the 10,000 round trips collapsing into a few dozen. On a real network, where each round trip costs more than on one laptop, the gap gets wider.

All together, the same work went from about five seconds to under a tenth of a second, with no change to the database. Measure on your own setup: wrap each variant in two `System.nanoTime()` calls and compare.

```smart header="Even faster: COPY"
For loading large files, PostgreSQL's `COPY` command streams rows in a compact format and beats any `INSERT`. The JDBC driver exposes it through `CopyManager` (`conn.unwrap(PGConnection.class).getCopyAPI()`). It's worth it for bulk imports of hundreds of thousands of rows or more.
```

`executeBatch()` returns an `int[]` with the number of rows each statement affected, in order. For `UPDATE` and `DELETE` that tells you which items matched nothing, which the second task uses. With `reWriteBatchedInserts`, the counts for rewritten inserts are reported as `Statement.SUCCESS_NO_INFO` (`-2`), because several rows went in as one statement.

## Summary

- Add the PostgreSQL driver (`org.postgresql:postgresql:42.7.15`), read the password from the environment, and use a pool in real services.
- Use `PreparedStatement` with `?` for every value. Let SQL join and aggregate; return small results.
- Map `numeric` to `BigDecimal` and `timestamptz` to `OffsetDateTime`. Primitive getters turn `NULL` into `0`; use `getObject(col, Long.class)` for nullable columns.
- `setAutoCommit(false)`, then `commit()` or `rollback()` in a `catch`, makes several statements all or nothing. Restore autocommit in `finally`, and keep transactions short.
- `RETURNING` fetches generated values in the same round trip.
- Batching with `addBatch` and `executeBatch` inside one transaction removes most round trips and commits; `reWriteBatchedInserts=true` helps inserts further. In one typical run it took 10,000 inserts from about 5 seconds to under 0.1.
