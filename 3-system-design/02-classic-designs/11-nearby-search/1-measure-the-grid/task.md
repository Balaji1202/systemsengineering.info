importance: 4

---

# Measure the grid yourself

Reproduce the article's measurement in Java with JDBC against Postgres 18:

1. Load 500,000 drivers at random positions in a 50 km square, with 1 km cell ids computed in a local projection, and an index on `(cell_x, cell_y)`.
2. For 200 random rider positions, run the full scan and the 9-cell query for the 10 nearest drivers within 1 km.
3. Check that both return identical results, and print p50 and p95 for each, plus the average number of candidates the cell query read.

Run Postgres with `docker run -d --name nearby-pg -e POSTGRES_PASSWORD=$PGPASSWORD -p 5432:5432 postgres:18` (choose your own password in `PGPASSWORD`), and add the JDBC driver:

```xml
<dependency>
    <groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId>
    <version>42.7.15</version>
</dependency>
```
