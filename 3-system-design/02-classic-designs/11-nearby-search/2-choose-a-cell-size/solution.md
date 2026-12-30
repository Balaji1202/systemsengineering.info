The program reloads the table for each cell size, then reads the box of cells around the rider, filters by exact distance and returns the nearest 10, also counting how many rows the box held.

```java
import java.sql.*;
import java.util.*;

public class NearbyCells {
    static final double LAT0 = 40.40, LON0 = -3.90;           // south-west corner of a 50 km square
    static final double KM_PER_DEG_LAT = 111.32;
    static final double KM_PER_DEG_LON = 111.32 * Math.cos(Math.toRadians(40.6));
    static final double RADIUS_KM = 1.0;

    public static void main(String[] args) throws Exception {
        String url = "jdbc:postgresql://localhost:55432/w12";
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            createDistanceFunction(db);
            System.out.println("cell    cells/query  candidates  p50 ms  p95 ms");
            for (double cellKm : new double[]{0.25, 0.5, 1.0, 2.0, 5.0}) {
                load(db, cellKm);
                int ring = (int) Math.ceil(RADIUS_KM / cellKm);       // cells needed on each side
                var random = new Random(7);
                List<Double> ms = new ArrayList<>();
                long candidates = 0;
                for (int q = 0; q < 200; q++) {
                    double lat = LAT0 + (5 + random.nextDouble() * 40) / KM_PER_DEG_LAT;
                    double lon = LON0 + (5 + random.nextDouble() * 40) / KM_PER_DEG_LON;
                    int cx = cell(lon - LON0, KM_PER_DEG_LON, cellKm);
                    int cy = cell(lat - LAT0, KM_PER_DEG_LAT, cellKm);
                    long t0 = System.nanoTime();
                    try (var ps = db.prepareStatement("""
                            WITH box AS (
                                SELECT id, c.distance_m(lat, lon, ?, ?) AS d FROM c.drivers
                                WHERE cell_x BETWEEN ? AND ? AND cell_y BETWEEN ? AND ?)
                            SELECT id, (SELECT count(*) FROM box) FROM box
                            WHERE d <= 1000 ORDER BY d, id LIMIT 10""")) {
                        ps.setDouble(1, lat); ps.setDouble(2, lon);
                        ps.setInt(3, cx - ring); ps.setInt(4, cx + ring);
                        ps.setInt(5, cy - ring); ps.setInt(6, cy + ring);
                        try (var rs = ps.executeQuery()) {
                            if (rs.next()) candidates += rs.getLong(2);
                            while (rs.next()) { }
                        }
                    }
                    ms.add((System.nanoTime() - t0) / 1e6);
                }
                Collections.sort(ms);
                int side = 2 * ring + 1;
                System.out.printf("%4.2f km  %6d      %7d    %5.1f   %5.1f%n", cellKm, side * side,
                        candidates / 200, ms.get(100), ms.get(190));
            }
        }
    }

    static int cell(double degrees, double kmPerDegree, double cellKm) {
        return (int) Math.floor(degrees * kmPerDegree / cellKm);
    }

    static void createDistanceFunction(Connection db) throws SQLException {
        try (Statement st = db.createStatement()) {
            st.execute("""
                CREATE OR REPLACE FUNCTION c.distance_m(lat1 float8, lon1 float8, lat2 float8, lon2 float8)
                RETURNS float8 LANGUAGE sql IMMUTABLE AS $$
                  SELECT 2 * 6371000 * asin(sqrt(
                    power(sin(radians(lat2 - lat1) / 2), 2) +
                    cos(radians(lat1)) * cos(radians(lat2)) * power(sin(radians(lon2 - lon1) / 2), 2)))
                $$""");
        }
    }

    static void load(Connection db, double cellKm) throws SQLException {
        try (Statement st = db.createStatement()) {
            st.execute("DROP TABLE IF EXISTS c.drivers");
            st.execute("CREATE TABLE c.drivers (id bigint PRIMARY KEY, lat float8, lon float8, cell_x int, cell_y int)");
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
                insert.setInt(4, cell(lon - LON0, KM_PER_DEG_LON, cellKm));
                insert.setInt(5, cell(lat - LAT0, KM_PER_DEG_LAT, cellKm));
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
}
```

A typical run (same laptop as the article):

```
cell    cells/query  candidates  p50 ms  p95 ms
0.25 km      81         1012      1.5     1.8
0.50 km      25         1250      1.4     2.0
1.00 km       9         1800      2.7     3.4
2.00 km       9         7198      8.8    12.0
5.00 km       9        45010     19.2    30.1
```

**Reading the table.** Latency follows candidates. Cells larger than the radius waste reads on the corners of a big box: at 5 km cells the query reads 45,000 rows to find 10. Cells smaller than the radius approximate the circle better: the 0.25 km grid reads about 1,000 rows, close to the ~630 drivers actually inside a 1 km circle at this density. Going much smaller stops paying off, because the number of cells per query grows with the square of `radius / cellSize`: at 50 m cells, a 1 km query would touch 41 × 41 = 1,681 cells, and every driver would change cell every few seconds, multiplying update work.

So for this uniform data, cells of about half the radius are the sweet spot: few candidates, few cells.

**In a skewed city,** no single size works. 80% of drivers in 2% of the area means downtown density is about 40 times the average: the 0.5 km grid would read tens of thousands of candidates downtown and almost nothing in the suburbs. Use cells that adapt to density: a quadtree that splits cells above a threshold, or H3 at a finer resolution in dense areas (and, for dispatch, a search that expands ring by ring until it has enough candidates instead of a fixed radius). Measure the candidates per query at the p99, not the average: the dense cells are where the latency lives.
