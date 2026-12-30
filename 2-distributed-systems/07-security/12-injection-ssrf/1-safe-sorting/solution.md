Map client-facing names to SQL fragments you wrote, and reject everything else:

```java
import java.sql.*;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

public class SortedOrders {
    // the only SQL fragments a client can choose between
    static final Map<String, String> SORT_COLUMNS = Map.of(
            "created", "created_at",
            "total", "total_cents");

    static List<String> list(Connection db, String owner, String sort, String dir) throws SQLException {
        String column = SORT_COLUMNS.get(sort);
        if (column == null) throw new IllegalArgumentException("unknown sort: " + sort);
        String direction = switch (dir) {
            case "asc" -> "ASC";
            case "desc" -> "DESC";
            default -> throw new IllegalArgumentException("unknown direction: " + dir);
        };
        // identifiers come from our map; values are still parameters
        String sql = "SELECT id, total_cents FROM orders WHERE owner = ? ORDER BY " + column + " " + direction + ", id";
        try (var st = db.prepareStatement(sql)) {
            st.setString(1, owner);
            var out = new ArrayList<String>();
            try (ResultSet rs = st.executeQuery()) {
                while (rs.next()) out.add(rs.getLong(1) + ":" + rs.getInt(2));
            }
            return out;
        }
    }

    public static void main(String[] args) throws Exception {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/security");
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            try (Statement st = db.createStatement()) {
                st.execute("DROP TABLE IF EXISTS orders");
                st.execute("CREATE TABLE orders (id bigint PRIMARY KEY, owner text, total_cents int, created_at timestamptz)");
                st.execute("""
                        INSERT INTO orders VALUES
                          (1, 'alice', 1999, now() - interval '3 days'),
                          (2, 'alice', 500,  now() - interval '1 day'),
                          (3, 'alice', 7250, now() - interval '2 days'),
                          (4, 'bob',   9999, now())""");
            }
            System.out.println("total desc:   " + list(db, "alice", "total", "desc"));
            System.out.println("created asc:  " + list(db, "alice", "created", "asc"));
            for (String[] bad : new String[][]{{"total; DROP TABLE orders", "asc"}, {"total", "asc, (SELECT 1)"}}) {
                try {
                    list(db, "alice", bad[0], bad[1]);
                } catch (IllegalArgumentException e) {
                    System.out.println("rejected:     " + e.getMessage());
                }
            }
        }
    }
}
```

```
total desc:   [3:7250, 1:1999, 2:500]
created asc:  [1:1999, 3:7250, 2:500]
rejected:     unknown sort: total; DROP TABLE orders
rejected:     unknown direction: asc, (SELECT 1)
```

The SQL string is still built by concatenation, but every piece that reaches it is either a constant or one of a handful of values from your own map, so input never becomes SQL. Two details: the client-facing names (`created`) don't have to match the column names (`created_at`), which keeps your schema private; and the trailing `, id` makes the order deterministic when values tie, which matters as soon as you paginate.
