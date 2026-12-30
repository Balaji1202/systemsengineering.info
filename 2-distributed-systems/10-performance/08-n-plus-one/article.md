# N+1 queries and round trips

You know the difference between one API call that returns 100 rows and 100 calls that return one row each. In the network panel, the second one is a long waterfall of tiny requests, and it's the classic way to make a page crawl.

The same pattern on the server, between your service and its database, is called the **N+1 query problem**. It's probably the most common cause of slow backend endpoints, and it has a nasty property: it's almost invisible on a developer's laptop.

## What N+1 looks like

To list the 100 newest orders with each customer's name, the code runs **one** query for the orders, then **one more query per order** for its customer: 1 + N queries.

```java
// 1 query for the orders, then 1 query per order for its customer
static List<OrderRow> nPlusOne(Connection conn) throws SQLException {
    var rows = new ArrayList<OrderRow>();
    try (var orders = conn.prepareStatement(
             "SELECT id, customer_id, total_cents FROM orders ORDER BY created_at DESC LIMIT 100");
         var customer = conn.prepareStatement("SELECT name FROM customers WHERE id = ?")) {
        var rs = orders.executeQuery();
        while (rs.next()) {
            customer.setLong(1, rs.getLong("customer_id"));
            try (var c = customer.executeQuery()) {
                c.next();
                rows.add(new OrderRow(rs.getLong("id"), rs.getLong("total_cents"), c.getString(1)));
            }
        }
    }
    return rows;
}
```

Nobody writes this on purpose. It appears when a loop calls a method that happens to query, or when an ORM loads a relationship lazily the first time you touch it. [Lazy loading](https://balaji1202.github.io/java.info/lazy-loading.html) on java.info shows the JPA version.

Each of those queries is fast for the database: a primary-key lookup takes microseconds. What's slow is the **round trip**. Every query is a message to the database and a reply back, and the app waits for each reply before sending the next.

![N+1 against a join](n-plus-one-round-trips.svg)

## Two fixes

**Join**, so the database does the matching and the app gets everything in one reply:

```java
// 1 query that joins
static List<OrderRow> join(Connection conn) throws SQLException {
    var rows = new ArrayList<OrderRow>();
    try (var st = conn.prepareStatement("""
            SELECT o.id, o.total_cents, c.name
            FROM orders o JOIN customers c ON c.id = o.customer_id
            ORDER BY o.created_at DESC LIMIT 100""")) {
        var rs = st.executeQuery();
        while (rs.next()) rows.add(new OrderRow(rs.getLong(1), rs.getLong(2), rs.getString(3)));
    }
    return rows;
}
```

**Batch**: fetch the orders, collect the customer ids, and fetch all those customers in one more query with `= ANY(?)`. Then match them up in memory. Two queries, whatever the number of orders:

```java
// 2 queries: the orders, then all their customers at once
static List<OrderRow> batched(Connection conn) throws SQLException {
    record O(long id, long customerId, long totalCents) {}
    var orders = new ArrayList<O>();
    try (var st = conn.prepareStatement(
            "SELECT id, customer_id, total_cents FROM orders ORDER BY created_at DESC LIMIT 100")) {
        var rs = st.executeQuery();
        while (rs.next()) orders.add(new O(rs.getLong(1), rs.getLong(2), rs.getLong(3)));
    }
    var names = new HashMap<Long, String>();
    Long[] ids = orders.stream().map(O::customerId).distinct().toArray(Long[]::new);
    try (var st = conn.prepareStatement("SELECT id, name FROM customers WHERE id = ANY(?)")) {
        st.setArray(1, conn.createArrayOf("bigint", ids));
        var rs = st.executeQuery();
        while (rs.next()) names.put(rs.getLong(1), rs.getString(2));
    }
    return orders.stream().map(o -> new OrderRow(o.id(), o.totalCents(), names.get(o.customerId()))).toList();
}
```

Batching is the one to reach for when a join isn't possible: the related data lives in another service, another database, or a cache. It's also what GraphQL's **DataLoader** does: it collects the ids requested during one tick and fetches them together.

## Measuring it, locally and "remotely"

The test database has 2,000 customers and 20,000 orders, in Postgres 18 running in Docker on the same laptop as the code. Create it in the `se-postgres` container from [setup](info:setup); the rest of this chapter uses it too:

```bash
docker exec -it se-postgres psql -U postgres -c 'CREATE DATABASE perf'
docker exec -it se-postgres psql -U postgres -d perf
```

```sql
CREATE TABLE customers (
    id   bigint PRIMARY KEY,
    name text NOT NULL
);
CREATE TABLE orders (
    id          bigint PRIMARY KEY,
    customer_id bigint NOT NULL REFERENCES customers (id),
    total_cents bigint NOT NULL,
    created_at  timestamptz NOT NULL
);
CREATE INDEX orders_created_at_idx ON orders (created_at);

INSERT INTO customers
SELECT i, 'customer ' || i FROM generate_series(1, 2000) i;
INSERT INTO orders
SELECT i, 1 + (i * 7919) % 2000, 500 + (i * 104729) % 100000,
       timestamptz '2026-01-01' + i * interval '1 minute'
FROM generate_series(1, 20000) i;
VACUUM ANALYZE customers, orders;
```

The whole program, `NPlusOne.java`: the three methods above, the `OrderRow` record they build, and a loop that warms up, runs each version 40 times, and prints the median and a hash of the result list, so we know all three return the same rows:

```java
import java.sql.*;
import java.util.*;

// Usage: java -cp "lib/*" NPlusOne.java
public class NPlusOne {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/perf");

    record OrderRow(long id, long totalCents, String customer) {}

    // 1 query for the orders, then 1 query per order for its customer
    static List<OrderRow> nPlusOne(Connection conn) throws SQLException {
        var rows = new ArrayList<OrderRow>();
        try (var orders = conn.prepareStatement(
                 "SELECT id, customer_id, total_cents FROM orders ORDER BY created_at DESC LIMIT 100");
             var customer = conn.prepareStatement("SELECT name FROM customers WHERE id = ?")) {
            var rs = orders.executeQuery();
            while (rs.next()) {
                customer.setLong(1, rs.getLong("customer_id"));
                try (var c = customer.executeQuery()) {
                    c.next();
                    rows.add(new OrderRow(rs.getLong("id"), rs.getLong("total_cents"), c.getString(1)));
                }
            }
        }
        return rows;
    }

    // 1 query that joins
    static List<OrderRow> join(Connection conn) throws SQLException {
        var rows = new ArrayList<OrderRow>();
        try (var st = conn.prepareStatement("""
                SELECT o.id, o.total_cents, c.name
                FROM orders o JOIN customers c ON c.id = o.customer_id
                ORDER BY o.created_at DESC LIMIT 100""")) {
            var rs = st.executeQuery();
            while (rs.next()) rows.add(new OrderRow(rs.getLong(1), rs.getLong(2), rs.getString(3)));
        }
        return rows;
    }

    // 2 queries: the orders, then all their customers at once
    static List<OrderRow> batched(Connection conn) throws SQLException {
        record O(long id, long customerId, long totalCents) {}
        var orders = new ArrayList<O>();
        try (var st = conn.prepareStatement(
                "SELECT id, customer_id, total_cents FROM orders ORDER BY created_at DESC LIMIT 100")) {
            var rs = st.executeQuery();
            while (rs.next()) orders.add(new O(rs.getLong(1), rs.getLong(2), rs.getLong(3)));
        }
        var names = new HashMap<Long, String>();
        Long[] ids = orders.stream().map(O::customerId).distinct().toArray(Long[]::new);
        try (var st = conn.prepareStatement("SELECT id, name FROM customers WHERE id = ANY(?)")) {
            st.setArray(1, conn.createArrayOf("bigint", ids));
            var rs = st.executeQuery();
            while (rs.next()) names.put(rs.getLong(1), rs.getString(2));
        }
        return orders.stream().map(o -> new OrderRow(o.id(), o.totalCents(), names.get(o.customerId()))).toList();
    }

    interface Version { List<OrderRow> run(Connection conn) throws SQLException; }

    public static void main(String[] args) throws SQLException {
        var versions = new LinkedHashMap<String, Version>();
        versions.put("N+1 loop", NPlusOne::nPlusOne);
        versions.put("JOIN", NPlusOne::join);
        versions.put("two queries (ANY)", NPlusOne::batched);
        try (var conn = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            for (var v : versions.entrySet()) {
                for (int i = 0; i < 10; i++) v.getValue().run(conn);              // warm up
                double[] millis = new double[40];
                int hash = 0;
                for (int i = 0; i < millis.length; i++) {
                    long t0 = System.nanoTime();
                    hash = v.getValue().run(conn).hashCode();
                    millis[i] = (System.nanoTime() - t0) / 1e6;
                }
                Arrays.sort(millis);
                System.out.printf("%-18s median %7.1f ms   (result hash %d)%n", v.getKey(), millis[millis.length / 2], hash);
            }
        }
    }
}
```

With the PostgreSQL driver in `lib`, as in [SQL from Java](info:sql-from-java), run `java -cp "lib/*" NPlusOne.java`. A typical run (the hash is the same as here only if your data is; what matters is that all three lines show the same one):

```
N+1 loop           median     4.9 ms   (result hash 1228283487)
JOIN               median     0.1 ms   (result hash 1228283487)
two queries (ANY)  median     0.2 ms   (result hash 1228283487)
```

Five milliseconds for the N+1 version. On a laptop, nobody would notice.

But in production the database isn't on the same machine. It's across a network, typically 0.5 to 1 ms away in the same data center, and more in another zone or region. To see what that does, put a small proxy between the app and the database that waits before forwarding each message, so every round trip gets slower:

```java
import java.io.*;
import java.net.*;

// A TCP proxy that waits a fixed delay before forwarding each chunk the client sends.
// Usage: java DelayProxy.java <listenPort> <targetHost> <targetPort> <delayMillis>
public class DelayProxy {
    public static void main(String[] args) throws IOException {
        int listen = Integer.parseInt(args[0]);
        String host = args[1];
        int port = Integer.parseInt(args[2]);
        long delay = Long.parseLong(args[3]);
        try (var server = new ServerSocket(listen)) {
            while (true) {
                Socket client = server.accept();
                Socket target = new Socket(host, port);
                client.setTcpNoDelay(true);
                target.setTcpNoDelay(true);
                Thread.startVirtualThread(() -> pump(client, target, delay));   // client -> database, delayed
                Thread.startVirtualThread(() -> pump(target, client, 0));       // database -> client
            }
        }
    }

    static void pump(Socket from, Socket to, long delay) {
        byte[] buf = new byte[64 * 1024];
        try (from; to) {
            InputStream in = from.getInputStream();
            OutputStream out = to.getOutputStream();
            int n;
            while ((n = in.read(buf)) > 0) {
                if (delay > 0) Thread.sleep(delay);
                out.write(buf, 0, n);
                out.flush();
            }
        } catch (IOException | InterruptedException e) {
            // one side closed: closing both ends (try-with-resources) ends the other pump too
        }
    }
}
```

```bash
java DelayProxy.java 56011 localhost 5432 1 &     # +1 ms per round trip
java DelayProxy.java 56015 localhost 5432 5 &     # +5 ms per round trip
```

The same program, pointed at the proxies with `DB_URL=jdbc:postgresql://localhost:56011/perf` and `DB_URL=jdbc:postgresql://localhost:56015/perf`:

```
                    local      +1 ms      +5 ms
N+1 loop           4.9 ms   186.8 ms   757.3 ms
JOIN               0.1 ms     2.5 ms     8.5 ms
two queries (ANY)  0.2 ms     4.0 ms    16.1 ms
```

(Typical runs. `Thread.sleep(1)` sleeps a little longer than 1 ms, and the driver sometimes sends a query as more than one message, so the added time per query is somewhat more than the nominal delay.)

With one millisecond between app and database, the N+1 version takes **187 ms**, 75 times the join. With five milliseconds, three quarters of a second. The database did the same work in every column: **the cost of a query is dominated by the round trip, not by the work.** And a local database, where round trips are free, hides exactly that cost.

```warn header="Your laptop lies about N+1"
On a local database, 101 queries cost a few milliseconds. In production, each one pays the network. If an endpoint is fast locally and slow in production with low database CPU, count its queries before you look at anything else.
```

## Finding N+1

- **Count queries per request.** An endpoint that sends 101 queries to list 100 items is the smoking gun. Export the count as a metric, and assert it in tests (task 1 builds this).
- **Traces.** Under one request span you'll see a comb of identical, short database spans.
- **The database's statistics.** Postgres's `pg_stat_statements` extension lists statements with their number of `calls` and mean time. A statement with a huge call count and a tiny mean is a lookup that's run in a loop.
- **ORM logs.** Turn on SQL logging in a test and look for the same statement repeating with different parameters.

## Other round-trip multipliers

N+1 is one instance of a general rule: **latency is the number of sequential round trips times the round-trip time, plus the work.** Watch for the same shape elsewhere:

- **Row-by-row inserts.** Inserting 1,000 rows with 1,000 `INSERT` statements is 1,000 round trips. Use JDBC batching (`addBatch` and `executeBatch`), a multi-row `INSERT ... VALUES`, or `COPY`. Task 2 measures this.
- **Chatty transactions.** `BEGIN`, five statements, `COMMIT` is seven round trips. Fold work into fewer statements where it's natural.
- **Independent calls made one after another.** If an endpoint needs the user's profile, their cart, and a recommendation, and none depends on the others, sequential calls cost the **sum** of the three latencies; concurrent calls cost the **maximum**. Task 3 measures this.
- **Fetching what you don't use.** `SELECT *` over a wide table to use two columns, or deep `OFFSET` pagination that makes the database read and throw away thousands of rows. [Pagination](https://balaji1202.github.io/java.info/pagination.html) on java.info covers keyset pagination, which avoids it.

When you do look at the queries themselves, the tools from [Query plans](info:query-plans) still apply. Rank statements by **total** time (calls times mean), not by the slowest single call: a 2 ms query called 50,000 times a minute costs more than a 2-second report run once an hour.

## Summary

- N+1 runs one query for a list and one more per item. Each query is cheap, but each pays a full round trip.
- On a local database N+1 looks harmless (5 ms here); with 1 ms of network per round trip it took 187 ms, 75 times the join.
- Fix it with a join, or with a batched second query (`WHERE id = ANY(?)`) when a join isn't possible. Check the results are identical.
- Find it by counting queries per request (metrics and tests), by traces, and by `pg_stat_statements` call counts.
- The general rule: minimize sequential round trips. Batch inserts, shorten chatty transactions, and run independent calls concurrently.
