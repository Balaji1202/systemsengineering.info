The harness creates a `distance_m` SQL function (the haversine formula), loads the data in batches of 10,000, then times both queries for the same rider positions and compares the results. Change the JDBC URL to your port (the run below used a container on port 55432).

```java
import java.sql.*;
import java.util.*;

public class NearbyBench {
    static final double LAT0 = 40.40, LON0 = -3.90;           // south-west corner of a 50 km square
    static final double KM_PER_DEG_LAT = 111.32;
    static final double KM_PER_DEG_LON = 111.32 * Math.cos(Math.toRadians(40.6));

    static final String SCAN = """
            SELECT id FROM c.drivers
            WHERE c.distance_m(lat, lon, ?, ?) <= 1000
            ORDER BY c.distance_m(lat, lon, ?, ?), id LIMIT 10""";

    static final String GRID = """
            SELECT id FROM c.drivers
            WHERE cell_x BETWEEN ? AND ? AND cell_y BETWEEN ? AND ?
              AND c.distance_m(lat, lon, ?, ?) <= 1000
            ORDER BY c.distance_m(lat, lon, ?, ?), id LIMIT 10""";

    public static void main(String[] args) throws Exception {
        String url = "jdbc:postgresql://localhost:55432/w12";
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            setUp(db);
            var random = new Random(7);
            List<Double> scanMs = new ArrayList<>(), gridMs = new ArrayList<>();
            long candidates = 0;
            for (int q = 0; q < 200; q++) {
                double lat = LAT0 + 2 / KM_PER_DEG_LAT + random.nextDouble() * 46 / KM_PER_DEG_LAT;
                double lon = LON0 + 2 / KM_PER_DEG_LON + random.nextDouble() * 46 / KM_PER_DEG_LON;
                int cx = cellX(lon), cy = cellY(lat);

                long t0 = System.nanoTime();
                List<Long> a = ids(db, SCAN, lat, lon, lat, lon);
                long t1 = System.nanoTime();
                List<Long> b = ids(db, GRID, cx - 1, cx + 1, cy - 1, cy + 1, lat, lon, lat, lon);
                long t2 = System.nanoTime();
                if (!a.equals(b)) throw new AssertionError("results differ");
                scanMs.add((t1 - t0) / 1e6);
                gridMs.add((t2 - t1) / 1e6);
                candidates += count(db, cx, cy);
            }
            report("scan every row", scanMs);
            report("9 grid cells  ", gridMs);
            System.out.printf("results identical; average candidates per query: %d%n", candidates / 200);
        }
    }

    static int cellX(double lon) { return (int) Math.floor((lon - LON0) * KM_PER_DEG_LON); }
    static int cellY(double lat) { return (int) Math.floor((lat - LAT0) * KM_PER_DEG_LAT); }

    static void setUp(Connection db) throws SQLException {
        try (Statement st = db.createStatement()) {
            st.execute("DROP TABLE IF EXISTS c.drivers");
            st.execute("CREATE TABLE c.drivers (id bigint PRIMARY KEY, lat float8, lon float8, cell_x int, cell_y int)");
            st.execute("""
                CREATE OR REPLACE FUNCTION c.distance_m(lat1 float8, lon1 float8, lat2 float8, lon2 float8)
                RETURNS float8 LANGUAGE sql IMMUTABLE AS $$
                  SELECT 2 * 6371000 * asin(sqrt(
                    power(sin(radians(lat2 - lat1) / 2), 2) +
                    cos(radians(lat1)) * cos(radians(lat2)) * power(sin(radians(lon2 - lon1) / 2), 2)))
                $$""");
        }
        var random = new Random(42);
        db.setAutoCommit(false);
        try (var insert = db.prepareStatement("INSERT INTO c.drivers VALUES (?, ?, ?, ?, ?)")) {
            for (int i = 0; i < 500_000; i++) {
                double lat = LAT0 + random.nextDouble() * 50 / KM_PER_DEG_LAT;
                double lon = LON0 + random.nextDouble() * 50 / KM_PER_DEG_LON;
                insert.setLong(1, i);
                insert.setDouble(2, lat);
                insert.setDouble(3, lon);
                insert.setInt(4, cellX(lon));
                insert.setInt(5, cellY(lat));
                insert.addBatch();
                if (i % 10_000 == 9_999) insert.executeBatch();
            }
        }
        db.commit();
        db.setAutoCommit(true);
        try (Statement st = db.createStatement()) {
            st.execute("CREATE INDEX ON c.drivers (cell_x, cell_y)");
            st.execute("ANALYZE c.drivers");
        }
    }

    static List<Long> ids(Connection db, String sql, Object... params) throws SQLException {
        try (var ps = db.prepareStatement(sql)) {
            for (int i = 0; i < params.length; i++) ps.setObject(i + 1, params[i]);
            var out = new ArrayList<Long>();
            try (var rs = ps.executeQuery()) {
                while (rs.next()) out.add(rs.getLong(1));
            }
            return out;
        }
    }

    static long count(Connection db, int cx, int cy) throws SQLException {
        try (var ps = db.prepareStatement(
                "SELECT count(*) FROM c.drivers WHERE cell_x BETWEEN ? AND ? AND cell_y BETWEEN ? AND ?")) {
            ps.setInt(1, cx - 1); ps.setInt(2, cx + 1); ps.setInt(3, cy - 1); ps.setInt(4, cy + 1);
            try (var rs = ps.executeQuery()) { rs.next(); return rs.getLong(1); }
        }
    }

    static void report(String name, List<Double> ms) {
        Collections.sort(ms);
        System.out.printf("%s: p50 %6.1f ms   p95 %6.1f ms%n",
                name, ms.get(ms.size() / 2), ms.get(ms.size() * 95 / 100));
    }
}
```

```bash
PGPASSWORD=... java -cp postgresql-42.7.15.jar NearbyBench.java
```

A typical run on a laptop (Apple M5, Postgres 18 in Docker):

```
scan every row: p50   92.6 ms   p95  119.4 ms
9 grid cells  : p50    2.4 ms   p95    5.4 ms
results identical; average candidates per query: 1801
```

Things worth noticing:

- Rider positions stay 2 km away from the square's edges, so every rider has a full ring of neighbor cells. At a real boundary (a city limit, a shard edge) the neighbor cells simply hold fewer drivers; the query stays correct.
- `ORDER BY distance, id` breaks ties deterministically. Without the `id`, two drivers at the same distance could come back in different orders from the two queries and the equality check would fail for the wrong reason.
- Run `EXPLAIN ANALYZE` on the cell query ([Query plans](info:query-plans)): you should see an index scan on `(cell_x, cell_y)` reading a couple of thousand rows, versus a (possibly parallel) sequential scan of the whole table for the first query.
