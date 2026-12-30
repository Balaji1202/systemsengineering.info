# The full path: frontend and backend together

A product screen takes 1.4 seconds to show. The browser's waterfall says the API was slow; the server's metrics say the endpoint answers in 90 ms. Both are right, and the missing time sits between them. Finding it means reading a network waterfall *and* a server profile, and lining them up on one timeline.

Users don't care whether time went to the database or to JavaScript. They experience one timeline, from tap to pixels. A systems engineer owns the whole of it.

## One request, end to end

For an interaction that fetches data, the time goes through:

1. **The client**: JavaScript before the request, then DNS, TCP, and TLS if there's no open connection ([DNS, TCP and TLS](info:dns-tcp-tls)).
2. **The network** to the nearest edge (CDN or load balancer), and from there to your region.
3. **The edge**: TLS termination, routing, maybe a queue.
4. **Your service**: waiting for a worker, the handler's CPU, calls to the database, caches, and other services, serialization.
5. **The network back**: the response's bytes, with TCP slow start for large ones ([Payload costs](info:payload-costs)).
6. **The client again**: parse the JSON, update state, render, paint.

![The full path of one request](full-path-timeline.svg)

Browser metrics such as TTFB and LCP include all of the server's time as one lump called "time to first byte". The work of a full-path investigation is to **split that lump**.

## Server-Timing: the server reports its own breakdown

The `Server-Timing` response header lets the server report how it spent its time. Browser DevTools show it in the Network panel, in each request's **Timing** tab, next to the browser's own phases:

```
Server-Timing: conn;dur=3.9, db;dur=1.0;desc="1 query", render;dur=0.1, total;dur=5.0
```

Each entry is a name, an optional duration in milliseconds, and an optional description. Here's a server that adds it to an orders endpoint, using the `perf` database from [N+1 queries](info:n-plus-one). It measures getting a database connection, the query, and building the JSON:

```java
import com.sun.net.httpserver.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadLocalRandom;

public class TimedServer {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/perf");

    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress(8086), 128);
        server.createContext("/orders", ex -> {
            long start = System.nanoTime();
            String traceId = UUID.randomUUID().toString().replace("-", "");          // 32 hex digits
            String spanId = Long.toHexString(ThreadLocalRandom.current().nextLong() | Long.MIN_VALUE); // 16 hex digits
            try (var conn = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
                long t0 = System.nanoTime();
                var sb = new StringBuilder("[");
                try (var st = conn.prepareStatement("""
                        SELECT o.id, o.total_cents, c.name
                        FROM orders o JOIN customers c ON c.id = o.customer_id
                        ORDER BY o.created_at DESC LIMIT 50""")) {
                    var rs = st.executeQuery();
                    long t1 = System.nanoTime();                       // query done
                    while (rs.next()) {
                        if (sb.length() > 1) sb.append(',');
                        sb.append("{\"id\":").append(rs.getLong(1))
                          .append(",\"totalCents\":").append(rs.getLong(2))
                          .append(",\"customer\":\"").append(rs.getString(3)).append("\"}");
                    }
                    byte[] body = sb.append(']').toString().getBytes(StandardCharsets.UTF_8);
                    long t2 = System.nanoTime();                       // JSON built
                    var h = ex.getResponseHeaders();
                    h.set("Content-Type", "application/json");
                    h.set("Server-Timing", String.format(
                        "conn;dur=%.1f, db;dur=%.1f;desc=\"1 query\", render;dur=%.1f, total;dur=%.1f",
                        ms(start, t0), ms(t0, t1), ms(t1, t2), ms(start, t2)));
                    h.set("traceparent", "00-" + traceId + "-" + spanId + "-01");
                    ex.sendResponseHeaders(200, body.length);
                    try (var out = ex.getResponseBody()) { out.write(body); }
                }
            } catch (SQLException e) {
                ex.sendResponseHeaders(500, -1);
                ex.close();
            }
        });
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
    }

    static double ms(long from, long to) { return (to - from) / 1e6; }
}
```

Fetching it with `curl`, which can print its own timing too:

```bash
curl -s -o /dev/null -D - \
  -w "client: connect %{time_connect}s, first byte %{time_starttransfer}s, total %{time_total}s\n" \
  localhost:8086/orders
```

```
Traceparent: 00-c6f78cf9ae26410da39392a65f5ecc23-f90d75631ce8dd75-01
Server-timing: conn;dur=3.9, db;dur=1.0;desc="1 query", render;dur=0.1, total;dur=5.0
client: connect 0.000140s, first byte 0.005717s, total 0.005827s
```

(A typical run on a laptop, the client and server on the same machine.) The client waited 5.7 ms for the first byte; the server accounts for 5.0 ms of it; the rest is the HTTP round trip. Inside the server, the query took 1 ms and **opening a database connection took 3.9 ms**, four times as long as the query. Without the breakdown you'd look at the query. With it, the fix is obvious: use a connection pool ([Connection pooling](info:connection-pooling)).

In production the same split works across the whole path. Say a page's TTFB is 380 ms and `Server-Timing` says `total;dur=55`: then 325 ms happened *before or after* your handler, in DNS, TLS, the network, the load balancer, or a queue in front of the server. Optimizing the handler can't fix that.

```warn header="Server-Timing is visible to everyone"
Anyone can open DevTools and read the header. Report durations and short labels, never query text, internal host names, or user data. Some teams send detailed entries only to authenticated staff.
```

The `traceparent` header in the example follows the W3C Trace Context format: a trace id and a span id. If your service already uses distributed tracing, returning the trace id lets you take a slow request you saw in the browser and find exactly that request's trace on the server ([Observability with RED metrics](info:observability-red)). A tracing library generates and propagates these ids for you; the hand-built one above only shows the shape.

## Budgets that span the stack

Set a goal at the user's level and split it into slices. For example, "opening the order list feels instant: under 300 ms at the p75 on mobile":

| Slice | Budget |
|---|---|
| Client JavaScript before the request | 30 ms |
| Network round trip to the edge (connection already open) | 80 ms |
| Edge and load balancer | 10 ms |
| API handler p75, including queries | 60 ms |
| Transfer of a compressed 20 KB response | 40 ms |
| Parse, state update, and render | 80 ms |
| **Total** | **300 ms** |

Now numbers become actionable. If the API's p75 is 400 ms, the work is on the server, probably round trips ([N+1 queries](info:n-plus-one)). If the API is 40 ms but the screen takes 900 ms, the backend isn't the problem: look at payload size, request waterfalls, and client rendering. Measure both ends **for the same requests** (the trace id makes that possible), or you'll compare unrelated samples.

## Frontend choices with backend consequences

- **Waterfalls of dependent requests.** The page fetches the user, then their orders (using the user id), then the items of the first order. Three sequential round trips at 80 ms each on mobile is 240 ms of pure waiting before any server work. Fix with one aggregated endpoint shaped for the screen (a **backend for frontend**), by embedding related data, or by requesting in parallel what doesn't depend on earlier results. Task 2 measures it.
- **Over-fetching.** A list endpoint returning 40 fields when the screen shows 3 costs serialization, bytes, and parse time on the phone.
- **Polling.** 5,000 open tabs polling every 2 seconds is 2,500 requests per second of mostly "nothing changed". Use [server-sent events](info:server-sent-events), or poll less often with backoff.
- **Client retries without jitter.** When the backend has a hiccup, every client retries at the same moment and makes it worse ([Reliability patterns](info:reliability-patterns)).
- **Prefetching and client caches** (React Query, SWR) make repeat visits instant and change the backend's traffic shape: more requests, but cacheable ones.
- **Optimistic UI** hides latency, but must reconcile when the server disagrees or the data is only eventually consistent.

## Backend choices with frontend consequences

- **Unstable latency** (a high p99) makes spinners flicker and skeletons pop in at random. A steady 150 ms feels better than a median of 50 ms with a tail of 2 seconds.
- **Streaming and partial results** (send the first rows as soon as they're ready) improve perceived speed more than shaving total time.
- **Pagination design** decides how infinite scroll behaves: cursor-based pages don't skip or repeat items when new ones arrive.
- **Fast, well-shaped errors** let the UI degrade gracefully instead of spinning until a timeout.
- **Idempotent endpoints** let the client retry safely after a network failure.

## Measure real users

Lab tests run on fast laptops and office Wi-Fi. Your users don't. **Real-user monitoring (RUM)** collects Web Vitals and API timings from real clients (the browser's Performance API exposes Server-Timing entries to JavaScript, too), segmented by device, connection type, and region. Look at the p75 and p95 on mobile, not the median on desktop.

## Summary

- Users feel one timeline: client work, connection setup, network, edge, server, transfer, and rendering. TTFB hides all server time in one lump.
- The `Server-Timing` header splits server time into named parts that DevTools shows next to the browser's own phases. In the example it showed that opening a connection cost four times the query.
- Return a trace id so a slow request seen in the browser can be found in server traces.
- Set a user-level budget and split it across the stack; measure both ends for the same requests before blaming either side.
- Request waterfalls, over-fetching, and polling are frontend choices with backend costs; unstable latency, streaming, and error shapes are backend choices with frontend effects.
- Measure real users on real devices and networks, at the p75 and beyond.
