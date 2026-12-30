`executeBatch()` returns one update count per statement, in the order they were added, so a count of 0 identifies the unknown SKU:

```java
import java.math.BigDecimal;
import java.sql.*;
import java.util.ArrayList;
import java.util.List;

public class PriceUpdate {

    record NewPrice(String sku, BigDecimal price) { }

    static Connection connect() throws SQLException {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");
        return DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"));
    }

    /** Applies all prices in one transaction; returns the SKUs that matched no product. */
    static List<String> apply(Connection conn, List<NewPrice> prices) throws SQLException {
        conn.setAutoCommit(false);
        try (PreparedStatement stmt = conn.prepareStatement(
                "UPDATE products SET price = ? WHERE sku = ?")) {
            for (NewPrice p : prices) {
                stmt.setBigDecimal(1, p.price());
                stmt.setString(2, p.sku());
                stmt.addBatch();
            }
            int[] counts = stmt.executeBatch();         // one count per statement, in order
            List<String> unknown = new ArrayList<>();
            for (int i = 0; i < counts.length; i++) {
                if (counts[i] == 0) {
                    unknown.add(prices.get(i).sku());
                }
            }
            if (unknown.isEmpty()) {
                conn.commit();
            } else {
                conn.rollback();
            }
            return unknown;
        } catch (SQLException e) {
            conn.rollback();
            throw e;
        } finally {
            conn.setAutoCommit(true);
        }
    }

    public static void main(String[] args) throws SQLException {
        try (Connection conn = connect()) {
            System.out.println(apply(conn, List.of(
                    new NewPrice("LIG-001", new BigDecimal("69.00")),
                    new NewPrice("TEX-009", new BigDecimal("15.00")),
                    new NewPrice("DEC-001", new BigDecimal("19.50")))));
            System.out.println(apply(conn, List.of(
                    new NewPrice("LIG-001", new BigDecimal("69.00")),
                    new NewPrice("DEC-001", new BigDecimal("19.50")))));
        }
    }
}
```

```
[TEX-009]
[]
```

The first call matched nothing for `TEX-009` and rolled back, so the lamp's price is unchanged. The second call committed both updates:

```sql
SELECT sku, price FROM products WHERE sku IN ('LIG-001', 'DEC-001');
```

```
   sku   | price
---------+-------
 LIG-001 | 69.00
 DEC-001 | 19.50
(2 rows)
```

Why roll back the whole list rather than apply the valid prices? A price list is usually meant as one unit: applying half of it leaves the catalog in a state nobody intended, and makes it unclear what to resend. All or nothing gives the caller a simple choice: fix the list and send it again.

The update counts are reliable here because `reWriteBatchedInserts` only rewrites `INSERT` statements. For a list of hundreds of thousands of prices, you'd load it into a temporary table with `COPY` and run a single `UPDATE products ... FROM new_prices`, letting the database find unknown SKUs with an anti-join. Run `shop.sql` again to restore the data.
