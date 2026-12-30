# Project: a performance investigation

A good bug report tells a story: the symptom, how to reproduce it, the cause, the fix, and the proof. A performance investigation is the same story with numbers. Written up well, it's also one of the most convincing pieces of evidence a backend engineer can show: anyone can check the numbers.

This project runs the whole method from this chapter on one endpoint, end to end, including a wrong turn. Then you'll do the same on a service of your own.

## The method, in order

1. **Write the goal as a number** ([Latency, throughput and queueing](info:latency-throughput-queueing)).
2. **Reproduce** with an open-loop load test against realistic data ([Load testing](info:load-testing)). Record the baseline three times and note the spread.
3. **Locate the bottleneck** with the decision tree ([Reading profiles](info:reading-profiles)). Write your hypotheses down **before** you look.
4. **Change one thing at a time.** After each change: check the output is identical, rerun the load test, and record the effect.
5. **Stop when the goal is met.** Write down what you deliberately didn't do.
6. **Guard the result** against regressions ([Performance regression testing](info:performance-regression-testing)).
7. **Translate it into capacity and cost** ([Capacity planning](info:capacity-planning)).

## The endpoint

`GET /orders` returns the 100 newest orders with each customer's name, from the Postgres database used in [N+1 queries](info:n-plus-one) (2,000 customers, 20,000 orders). Two switches let us apply fixes one at a time: `-Dpool=true` borrows connections from a HikariCP pool of 8 instead of opening one per request, and `-Djoin=true` uses one join instead of a query per order:

```java
import com.sun.net.httpserver.HttpServer;
import com.zaxxer.hikari.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.*;
import java.util.concurrent.Executors;

public class OrdersService {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:56011/perf");
    static final boolean POOLED = Boolean.getBoolean("pool");
    static final boolean JOIN = Boolean.getBoolean("join");
    static HikariDataSource pool;

    static Connection connect() throws SQLException {
        if (POOLED) return pool.getConnection();
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    public static void main(String[] args) throws Exception {
        if (POOLED) {
            var config = new HikariConfig();
            config.setJdbcUrl(URL);
            config.setUsername("postgres");
            config.setPassword(System.getenv("PGPASSWORD"));
            config.setMaximumPoolSize(8);
            pool = new HikariDataSource(config);
        }
        var server = HttpServer.create(new InetSocketAddress(8090), 1024);
        server.createContext("/orders", ex -> {
            try (var conn = connect()) {
                byte[] body = (JOIN ? joined(conn) : nPlusOne(conn)).getBytes(StandardCharsets.UTF_8);
                ex.sendResponseHeaders(200, body.length);
                try (var out = ex.getResponseBody()) { out.write(body); }
            } catch (SQLException e) {
                ex.sendResponseHeaders(500, -1);
                ex.close();
            }
        });
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println("pool=" + POOLED + " join=" + JOIN);
    }

    // The two queries from the N+1 article, each building the same JSON array.
    static String nPlusOne(Connection conn) throws SQLException {
        var sb = new StringBuilder("[");
        try (var orders = conn.prepareStatement(
                 "SELECT id, customer_id, total_cents FROM orders ORDER BY created_at DESC LIMIT 100");
             var customer = conn.prepareStatement("SELECT name FROM customers WHERE id = ?")) {
            var rs = orders.executeQuery();
            while (rs.next()) {
                customer.setLong(1, rs.getLong("customer_id"));
                try (var c = customer.executeQuery()) {
                    c.next();
                    append(sb, rs.getLong("id"), rs.getLong("total_cents"), c.getString(1));
                }
            }
        }
        return sb.append(']').toString();
    }

    static String joined(Connection conn) throws SQLException {
        var sb = new StringBuilder("[");
        try (var st = conn.prepareStatement("""
                SELECT o.id, o.total_cents, c.name
                FROM orders o JOIN customers c ON c.id = o.customer_id
                ORDER BY o.created_at DESC LIMIT 100""")) {
            var rs = st.executeQuery();
            while (rs.next()) append(sb, rs.getLong(1), rs.getLong(2), rs.getString(3));
        }
        return sb.append(']').toString();
    }

    static void append(StringBuilder sb, long id, long totalCents, String customer) {
        if (sb.length() > 1) sb.append(',');
        sb.append("{\"id\":").append(id).append(",\"totalCents\":").append(totalCents)
          .append(",\"customer\":\"").append(customer).append("\"}");
    }
}
```

The database sits behind the `DelayProxy` from [N+1 queries](info:n-plus-one) with 1 ms per round trip (`java DelayProxy.java 56011 localhost 5432 1`), so the laptop behaves like a service talking to a database in the same data center. That matters: on a local database with free round trips, this investigation would find nothing. The service's default `DB_URL` points at the proxy.

The load generator, `OpenLoad.java`, is the open-loop client from [Load testing](info:load-testing) turned into a command-line tool. It counts errors and distinct response bodies, so every row below also proves the responses stayed identical:

```java
import java.net.URI;
import java.net.http.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.LongAdder;

// The open-loop client from Load testing as a command-line tool. Latency is measured from the
// intended send time; it also counts errors and distinct response bodies.
// Usage: java OpenLoad.java <url> <rate> <seconds>
public class OpenLoad {
    public static void main(String[] args) throws Exception {
        var client = HttpClient.newHttpClient();
        var req = HttpRequest.newBuilder(URI.create(args[0])).build();
        int rate = Integer.parseInt(args[1]), total = rate * Integer.parseInt(args[2]);
        var latencies = new ConcurrentLinkedQueue<Long>();
        var bodies = ConcurrentHashMap.<Integer>newKeySet();
        var errors = new LongAdder();
        long start = System.nanoTime(), interval = 1_000_000_000L / rate;
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < total; i++) {
                long intended = start + i * interval;
                long sleep = intended - System.nanoTime();
                if (sleep > 0) Thread.sleep(sleep / 1_000_000, (int) (sleep % 1_000_000));
                pool.submit(() -> {
                    try {
                        var resp = client.send(req, HttpResponse.BodyHandlers.ofString());
                        if (resp.statusCode() != 200) errors.increment();
                        else bodies.add(resp.body().hashCode());
                    } catch (Exception e) {
                        errors.increment();
                    }
                    latencies.add(System.nanoTime() - intended);   // measured from the schedule
                });
            }
        }
        long[] s = latencies.stream().mapToLong(Long::longValue).sorted().toArray();
        System.out.printf("%d req/s | p50 %.1f ms | p99 %.1f ms | max %.1f ms | errors %d | distinct bodies %d%n",
            rate, at(s, 50), at(s, 99), s[s.length - 1] / 1e6, errors.sum(), bodies.size());
    }

    static double at(long[] sorted, double p) {
        return sorted[(int) Math.ceil(p / 100 * sorted.length) - 1] / 1e6;
    }
}
```

With the proxy running, start the service with the switches you want and send it load from a second terminal; the first, short run is the warm-up:

```bash
java -Dpool=true -Djoin=false -cp "lib/*" OrdersService.java
java OpenLoad.java http://localhost:8090/orders 50 5
java OpenLoad.java http://localhost:8090/orders 50 20
```

## Goal and baseline

**Goal:** p99 of `GET /orders` under 100 ms at 50 requests per second, with the database 1 ms away.

Baseline (no pool, N+1), after a 5-second warm-up, three runs of 20 seconds:

```
50 req/s | p50 189.2 ms | p99 213.8 ms | max 220.7 ms | errors 0 | distinct bodies 1
50 req/s | p50 188.1 ms | p99 215.1 ms | max 222.2 ms | errors 0 | distinct bodies 1
50 req/s | p50 192.4 ms | p99 224.9 ms | max 248.3 ms | errors 0 | distinct bodies 1
```

The spread between runs is about 5%. The goal is missed by a factor of two.

## Hypotheses, written first

1. **Opening a database connection per request** is expensive. [The full path](info:full-path) measured several milliseconds for it locally, and several round trips through the proxy should cost more.
2. **N+1**: 101 queries at about 1.8 ms each through the proxy would explain most of the 190 ms.
3. JSON building: unlikely, about 100 small objects.

The two plausible causes point at two fixes. The pool looks like the smaller, safer change, so it goes first.

## Change 1: the pool, and a surprise

```
pool=true join=false
50 req/s | p50 3053.2 ms | p99 6148.6 ms | max 6203.0 ms | errors 0 | distinct bodies 1
50 req/s | p50 3375.1 ms | p99 6825.5 ms | max 6884.9 ms | errors 0 | distinct bodies 1
50 req/s | p50 3249.0 ms | p99 6588.8 ms | max 6646.8 ms | errors 0 | distinct bodies 1
```

The p99 went from 214 ms to **6.1 seconds**. The "obvious improvement" made it thirty times worse.

Don't write "pooling didn't help" and move on. A result that contradicts the hypothesis is the most valuable data point of the investigation; explain it before continuing. [Little's law](info:latency-throughput-queueing) does it in one line. Each request holds its connection for about 190 ms (the 101 round trips). At 50 requests per second, the connections needed are:

```text
L = λ × W = 50 × 0.19 ≈ 9.5 connections
```

The pool has 8. It can complete at most `8 / 0.19 ≈ 42` requests per second, less than the 50 arriving, so the queue for a connection grows for the whole run, and the latency with it. Without a pool, every request opened its own connection, so the endpoint had unlimited concurrency and never queued: slow, but stable.

The pool didn't cause the problem; it **exposed** it. Holding a connection for 190 ms is the real defect, and that's the N+1.

## Change 2: the join

```
pool=true join=true
50 req/s | p50 9.7 ms | p99 13.7 ms | max 29.2 ms | errors 0 | distinct bodies 1
50 req/s | p50 9.7 ms | p99 13.5 ms | max 32.2 ms | errors 0 | distinct bodies 1
50 req/s | p50 9.4 ms | p99 13.4 ms | max 29.1 ms | errors 0 | distinct bodies 1
```

p99 **13.5 ms**, against a goal of 100 ms, with identical responses. Each request now holds a connection for a few milliseconds, so 8 connections are plenty: `50 × 0.01 = 0.5` busy on average.

Was the pool worth keeping? Check by removing it again, with the join in place:

```
pool=false join=true
50 req/s | p50 23.6 ms | p99 30.6 ms | max 43.0 ms | errors 0 | distinct bodies 1
```

Without the pool, the p99 is 31 ms instead of 13.5 ms. Both changes matter, and the order in which you test them changes the story. This is why each change gets its own measurement.

## How much headroom?

The goal is met at 50 requests per second. A quick ramp of the final version, 15 seconds per step:

```
200 req/s | p50 4.4 ms | p99 5.8 ms | max 30.2 ms | errors 0
400 req/s | p50 3.4 ms | p99 4.3 ms | max 36.7 ms | errors 0
800 req/s | p50 2.6 ms | p99 3.1 ms | max 39.0 ms | errors 0
1600 req/s | p50 2.0 ms | p99 3.0 ms | max 44.4 ms | errors 0
```

At 1,600 requests per second, 32 times the target, the p99 is still 3 ms; we stopped there rather than search for the knee. Note an oddity: latency *fell* as the rate rose. We didn't investigate it. A likely explanation is that an idle laptop's CPUs sleep deeper and wake slower at low load, but that's a guess, and the report should say so rather than explain it away.

The baseline could serve 50 requests per second only by keeping about 10 database connections busy. The final version serves 1,600 requests per second with 8 connections and no queue. For [capacity planning](info:capacity-planning), that's the headline: the endpoint went from "the connection pool limits us to about 40 requests per second per instance" to "the database is no longer the constraint at any rate we've tested".

## What we didn't do, and why

- **Cache the order list.** The goal was met without it, and a cache would add staleness to data that changes with every new order.
- **Tune JSON output.** It was never on the critical path.
- **Find the exact knee.** Well beyond the goal; worth doing before a capacity review, not now.

## Guard it

Two deterministic checks keep this from coming back ([Performance regression testing](info:performance-regression-testing)):

- a query-count test: `GET /orders` runs **at most 1 query** (the counting `Connection` from [N+1 queries](info:n-plus-one), task 1),
- a pool-size sanity check in the capacity plan: rate × connection hold time must stay under half the pool size at peak.

## The report

Write it up as `PERF-INVESTIGATION.md` with these sections:

1. **Summary**, three sentences: what was slow, why, what changed, and the headline result.
2. **Goal and method**: the goal, load model, data, environment, tools, and how many runs.
3. **Baseline**: the table, with the spread between runs.
4. **Investigation**: each hypothesis with the evidence for or against, **including the ones that were wrong**.
5. **Changes**: one row per change with its measured effect and the equivalence check.
6. **Results**: before and after at the target load, headroom, capacity and cost impact.
7. **Guards**: the tests that keep it fixed.
8. **Not done, risks, and follow-ups.**

The summary for this one could read:

> `GET /orders` had a p99 of 214 ms at 50 requests per second (goal: 100 ms) because it ran 101 queries per request, 1 ms apart, holding a database connection for 190 ms. Adding a connection pool first made the p99 6.1 seconds, because 50 req/s × 0.19 s needs 9.5 connections and the pool had 8; replacing the N+1 loop with a join brought the p99 to 13.5 ms with identical responses (3 runs each, open-loop load, laptop with a simulated 1 ms database round trip; absolute numbers are indicative, ratios are what we trust). A query-count test now fails if the endpoint runs more than one query.

Notice what it contains: the setup, the cause with evidence, each change's effect with units, the equivalence check, the noise, the caveat, and the guard. And the wrong turn, which shows the reader you measure instead of assuming.

## Your turn

Pick a real slow thing: an endpoint or job at work, or the service you built in [the project chapter](info:capstone-rfc) under a realistic load. Run the method above in order, investigate with at least three different views (a profile, a trace or query data, and a metric), write your hypotheses before measuring, and produce the report. Then ask a backend colleague to reproduce one of your measurements.

## Summary

- An investigation is a story with numbers: goal, reproduction, hypotheses written in advance, one change at a time with an equivalence check, results, guards, and what you didn't do.
- The order of changes matters: adding a pool first made the p99 thirty times worse, because the N+1 loop held each connection for 190 ms and 8 connections could serve only about 42 requests per second.
- Explain every surprising result before moving on; here Little's law explained it in one line.
- Fixing the cause (one join) brought the p99 from 214 ms to 13.5 ms with identical output, and the pool then helped further (31 ms without it).
- State the setup, noise, and caveats, including anything you saw but didn't explain, and add a deterministic guard so the fix stays fixed.
