# OLTP and OLAP

Picture a dashboard: signups per day, revenue by country, average order value. Run its queries on the production database and they're slow, and they slow down the product's own queries too. The reason is architectural, and it's one of the most useful ideas in this chapter: **the data layout that's best for running a product is the opposite of the one that's best for analyzing it.**

## Two kinds of workload

**OLTP** (online transaction processing) is the application's workload. Many small, fast operations: fetch one customer's orders, insert a payment, decrement a stock count. Each touches a handful of rows, found by key through an index. It needs low latency and transactions. Postgres and MySQL are built for this.

**OLAP** (online analytical processing) is the analyst's workload. A few big queries that scan millions of rows, but only a few **columns** of each: "average order value by country over the last year". The results are small summaries. A few seconds of latency is fine; reading huge amounts of data efficiently is not optional.

## Row stores and column stores

![Row and column layouts of the same orders](oltp-olap-row-vs-column.svg)

A **row-oriented** store keeps all of one row's fields together: id, customer, country, amount, timestamp, status, address, then the next row. Reading or updating one whole row is a single nearby access, which is perfect for OLTP. But to compute `avg(amount)` grouped by `country`, it must read every field of every row and throw most of it away.

A **column-oriented** store keeps each column together: all the countries in one place, all the amounts in another. A query that needs two columns reads only those two. And because similar values sit side by side, columns compress very well (a column of country codes has only a few distinct values; sorted timestamps differ by small amounts), and the CPU can process them in tight loops over arrays. The cost: reading or updating one whole row touches every column file.

## Measuring the layout

The idea is easy to test without any database. This program writes 5 million orders twice: once as a row file (66 bytes per order, including a 40-byte address), and once as one file per column. Then it computes total order value per country from each.

```java
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Random;
import static java.nio.file.StandardOpenOption.*;

public class ColumnScan {
    static final int N = 5_000_000;
    static final int ROW_SIZE = 8 + 4 + 1 + 4 + 8 + 1 + 40;   // id, customer, country, amount, time, status, address
    static final String[] COUNTRIES = {"US", "IN", "DE", "BR", "JP", "FR", "GB", "CA"};

    public static void main(String[] args) throws IOException {
        Path dir = Files.createTempDirectory("orders");
        writeFiles(dir);

        for (int run = 1; run <= 3; run++) {
            long t0 = System.nanoTime();
            long[] rowResult = scanRows(dir.resolve("orders.rows"));
            long t1 = System.nanoTime();
            long[] colResult = scanColumns(dir.resolve("country.col"), dir.resolve("amount.col"));
            long t2 = System.nanoTime();
            System.out.printf("run %d: row file %d ms, column files %d ms, same answer: %b%n",
                    run, (t1 - t0) / 1_000_000, (t2 - t1) / 1_000_000,
                    java.util.Arrays.equals(rowResult, colResult));
        }
        System.out.printf("bytes read: row file %d MB, column files %d MB%n",
                Files.size(dir.resolve("orders.rows")) >> 20,
                (Files.size(dir.resolve("country.col")) + Files.size(dir.resolve("amount.col"))) >> 20);

        try (var files = Files.list(dir)) {
            for (Path f : files.toList()) Files.delete(f);
        }
        Files.delete(dir);
    }

    // Total order value per country, reading every byte of every row.
    static long[] scanRows(Path file) throws IOException {
        long[] sum = new long[COUNTRIES.length];
        try (FileChannel ch = FileChannel.open(file, READ)) {
            ByteBuffer buf = ByteBuffer.allocateDirect(ROW_SIZE * 8192);
            while (ch.read(buf) > 0) {
                buf.flip();
                while (buf.remaining() >= ROW_SIZE) {
                    int base = buf.position();
                    int country = buf.get(base + 12);
                    int amount = buf.getInt(base + 13);
                    sum[country] += amount;
                    buf.position(base + ROW_SIZE);
                }
                buf.compact();
            }
        }
        return sum;
    }

    // The same answer, reading only the two columns the query needs.
    static long[] scanColumns(Path countryFile, Path amountFile) throws IOException {
        long[] sum = new long[COUNTRIES.length];
        try (FileChannel c = FileChannel.open(countryFile, READ);
             FileChannel a = FileChannel.open(amountFile, READ)) {
            ByteBuffer cb = ByteBuffer.allocateDirect(65_536);
            ByteBuffer ab = ByteBuffer.allocateDirect(65_536 * 4);
            while (c.read(cb) > 0) {
                cb.flip();
                ab.clear().limit(cb.remaining() * 4);   // exactly one amount per country byte
                while (ab.hasRemaining()) a.read(ab);
                ab.flip();
                while (cb.hasRemaining()) {
                    sum[cb.get()] += ab.getInt();
                }
                cb.clear();
            }
        }
        return sum;
    }

    static void writeFiles(Path dir) throws IOException {
        Random rnd = new Random(42);
        byte[] address = java.util.Arrays.copyOf("221B Baker Street, London NW1 6XE".getBytes(), 40);
        try (FileChannel rows = FileChannel.open(dir.resolve("orders.rows"), CREATE, WRITE);
             FileChannel country = FileChannel.open(dir.resolve("country.col"), CREATE, WRITE);
             FileChannel amount = FileChannel.open(dir.resolve("amount.col"), CREATE, WRITE)) {
            ByteBuffer r = ByteBuffer.allocate(ROW_SIZE * 8192);
            ByteBuffer c = ByteBuffer.allocate(8192);
            ByteBuffer a = ByteBuffer.allocate(8192 * 4);
            for (int i = 0; i < N; i++) {
                byte ctry = (byte) rnd.nextInt(COUNTRIES.length);
                int amt = 500 + rnd.nextInt(20_000);
                r.putLong(i).putInt(rnd.nextInt(1_000_000)).put(ctry).putInt(amt)
                 .putLong(1_767_225_600_000L + i * 6_000L).put((byte) rnd.nextInt(3)).put(address, 0, 40);
                c.put(ctry);
                a.putInt(amt);
                if (!c.hasRemaining()) {
                    r.flip(); rows.write(r); r.clear();
                    c.flip(); country.write(c); c.clear();
                    a.flip(); amount.write(a); a.clear();
                }
            }
            r.flip(); rows.write(r); c.flip(); country.write(c); a.flip(); amount.write(a);
        }
    }
}
```

A typical run on a laptop with an SSD:

```
run 1: row file 31 ms, column files 13 ms, same answer: true
run 2: row file 25 ms, column files 6 ms, same answer: true
run 3: row file 22 ms, column files 5 ms, same answer: true
bytes read: row file 314 MB, column files 23 MB
```

The column version read **14 times less data** and ran about four times faster. Here the files were just written, so they were served from the operating system's memory cache; on a cold disk, or a table of a few hundred gigabytes, the time follows the bytes read much more closely. Real column stores widen the gap further with compression and vectorized execution.

## The other side: point lookups

Now the OLTP question. Put 5 million similar orders in Postgres, in the `lab` database from [data models](info:data-models), with an index on `customer_id`:

```sql
CREATE TABLE orders_big (
    id           bigint PRIMARY KEY,
    customer_id  int NOT NULL,
    country      text NOT NULL,
    amount_cents int NOT NULL,
    created_at   timestamptz NOT NULL,
    status       text NOT NULL,
    address      text NOT NULL
);
INSERT INTO orders_big
SELECT g,
       (random() * 999999)::int,
       (ARRAY['US','IN','DE','BR','JP','FR','GB','CA'])[1 + (random() * 7)::int],
       500 + (random() * 20000)::int,
       '2026-01-01'::timestamptz + g * interval '6 seconds',
       (ARRAY['paid','shipped','refunded'])[1 + (random() * 2)::int],
       '221B Baker Street, London NW1 6XE'
FROM generate_series(1, 5000000) g;
CREATE INDEX ON orders_big (customer_id);
VACUUM ANALYZE orders_big;
```

The table and its indexes take about 670 MB. With `\timing` on, run an analytic query and a point lookup (a typical run; run each twice and take the second time, once the data is in memory):

```sql
SELECT country, round(avg(amount_cents) / 100.0, 2) AS avg_order
FROM orders_big GROUP BY country;            -- Time: 184.864 ms

SELECT id, amount_cents FROM orders_big
WHERE customer_id = 4242;                    -- Time: 0.078 ms
```

The analytic query has to read the whole table (Postgres used several parallel workers to do it). The point lookup follows the index to a handful of rows (about five: 5 million orders over a million customers) and is done in well under a millisecond: no column store comes close to that, because fetching whole rows is exactly what they're bad at.

```smart header="With a real column engine"
One run of the same comparison used DuckDB, a column engine, reading a Parquet file (a compressed columnar format), on five million events, on a single small CPU core. The Parquet file was 61 MB against 195 MB of CSV. A `GROUP BY` took 35 ms in DuckDB against 660 ms in Postgres (about 19×), while fetching one user's rows took 9 ms in DuckDB against 0.08 ms with a Postgres index (about 100× slower). Absolute numbers depend on the machine; the ratios are the lesson.
```

## The standard architecture

Since each workload wants a different layout, most companies run both:

1. The **application database** (Postgres) serves the product.
2. A pipeline copies data into an **analytics store**: a data warehouse (BigQuery, Snowflake, Redshift) or a columnar engine (ClickHouse, DuckDB). The copy is a nightly batch job (**ETL**: extract, transform, load) or a continuous stream of changes (**change data capture**, which reads the database's own log; see [the log abstraction](info:log-abstraction)).
3. Analysts and dashboards query the analytics store, so they can't slow the product down.

For a product engineer, the rule is simple: **don't point dashboards at the production primary.** If the product itself needs analytics screens (an admin panel, a "your year in review" page), read from a replica ([replication](info:replication)) or from the warehouse, and cache the results.

```warn header="Reports on the primary"
A long analytic query on the primary competes for CPU and memory with customer requests, pushes useful pages out of the cache, and holds an old snapshot open, which stops `VACUUM` from cleaning up dead rows on every table in the database. One forgotten report can degrade the whole product for hours.
```

## What goes wrong in real systems

- **Heavy reports on the primary database.**
- **Stale analytics nobody notices:** a pipeline that stopped three days ago.
- **Using the warehouse for transactional reads** because "it has all the data".
- **Two dashboards that compute "active user" differently.**
- **Copying personal data into analytics** without the same access controls.

## Summary

- OLTP is many small keyed reads and writes; OLAP is a few big scans of a few columns.
- Row stores keep a row's fields together (great for OLTP); column stores keep a column's values together (great for OLAP, and they compress well).
- Scanning two columns of 5 million orders read 23 MB from column files against 314 MB from a row file. A point lookup in an indexed row store took 0.08 ms.
- Run both: the product's database for OLTP, a warehouse or column engine fed by a pipeline for analytics. Keep dashboards off the primary.
