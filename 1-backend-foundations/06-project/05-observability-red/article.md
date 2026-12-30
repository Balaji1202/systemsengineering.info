# Metrics, traces and the RED method

A customer reports that the scheduler "feels slow". That isn't a diagnosis. To find out what's slow, for whom, and since when, the running system has to describe itself, all the time, through numbers, logs, and traces. That's **observability**.

java.info shows the framework way: Spring Boot's [Actuator](https://balaji1202.github.io/java.info/actuator.html) exposes metrics through Micrometer, and [tracing](https://balaji1202.github.io/java.info/tracing.html) adds trace ids to every log line. Here we build the same things by hand on [our scheduler](info:containerize), small enough to see every moving part, and then use them to diagnose a real problem.

## Three kinds of evidence

- **Logs:** individual events with details ("job 42 failed: timeout"). Best for "what happened to this one thing?". We have them since [the ingestion API](info:ingestion-api).
- **Metrics:** numbers over time, cheap to store and fast to query. Best for "is the system healthy, and where is it heading?", and for alerts.
- **Traces:** the path of one request across processes, with the timing of each step. Best for "where did the time go?".

## The RED method

For anything that serves requests, three metrics tell you most of what you need:

- **R**ate: requests per second.
- **E**rrors: failed requests per second, or as a fraction of all requests.
- **D**uration: how long requests take, as a **distribution**, not an average.

Its sibling for resources (CPU, disks, pools) is **USE**: utilization, saturation, errors.

Duration must be percentiles: p50, p95, p99. An average hides the slow tail. If 1% of requests take 5 seconds, the average barely moves, but one user in a hundred is having a terrible time, and a page that makes 20 backend calls hits at least one of those slow calls on about one load in five (1 − 0.99²⁰ ≈ 0.18). [Scalability and percentiles](info:scalability-percentiles) goes deeper.

## Prometheus and its text format

**Prometheus** is the standard open-source metrics system. Your service serves a `/metrics` page of plain text; Prometheus **scrapes** it every few seconds and stores each number as a time series. The page looks like this:

```
# TYPE http_requests_total counter
http_requests_total{route="/jobs",code="201"} 6
http_requests_total{route="/jobs",code="400"} 1
# TYPE jobs_ready gauge
jobs_ready 6.0
```

Each line is a metric name, optional **labels** in braces, and a value. Three types cover nearly everything:

- A **counter** only goes up: requests served, jobs finished. Prometheus computes rates from it.
- A **gauge** goes up and down: queue depth, connections in use.
- A **histogram** counts observations into **buckets** (how many requests took at most 5 ms, at most 10 ms, …), from which Prometheus estimates percentiles.

## A small metrics registry

In a real service you'd use Micrometer with its Prometheus registry, which is what Spring Boot does. Writing a minimal one shows there's no magic. `Metrics.java`:

```java
import java.util.Map;
import java.util.concurrent.ConcurrentSkipListMap;
import java.util.concurrent.atomic.DoubleAdder;
import java.util.concurrent.atomic.LongAdder;
import java.util.function.DoubleSupplier;

// Just enough of the Prometheus text format for counters, gauges and histograms.
final class Metrics {
    static final double[] BUCKETS = {0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10};

    private final Map<String, Map<String, LongAdder>> counters = new ConcurrentSkipListMap<>();
    private final Map<String, Map<String, Histogram>> histograms = new ConcurrentSkipListMap<>();
    private final Map<String, DoubleSupplier> gauges = new ConcurrentSkipListMap<>();

    static final class Histogram {
        final LongAdder[] buckets = new LongAdder[BUCKETS.length];
        final LongAdder count = new LongAdder();
        final DoubleAdder sum = new DoubleAdder();

        Histogram() {
            for (int i = 0; i < buckets.length; i++) buckets[i] = new LongAdder();
        }

        void observe(double value) {
            for (int i = 0; i < BUCKETS.length; i++) {
                if (value <= BUCKETS[i]) {
                    buckets[i].increment();
                    break;
                }
            }
            count.increment();
            sum.add(value);
        }
    }

    // labels look like: route="/jobs",code="201"
    void inc(String name, String labels) {
        counters.computeIfAbsent(name, n -> new ConcurrentSkipListMap<>())
                .computeIfAbsent(labels, l -> new LongAdder()).increment();
    }

    void observe(String name, String labels, double seconds) {
        histograms.computeIfAbsent(name, n -> new ConcurrentSkipListMap<>())
                .computeIfAbsent(labels, l -> new Histogram()).observe(seconds);
    }

    void gauge(String name, DoubleSupplier value) {
        gauges.put(name, value);
    }

    String scrape() {
        var out = new StringBuilder();
        counters.forEach((name, series) -> {
            out.append("# TYPE ").append(name).append(" counter\n");
            series.forEach((labels, c) ->
                    out.append(name).append('{').append(labels).append("} ").append(c.sum()).append('\n'));
        });
        histograms.forEach((name, series) -> {
            out.append("# TYPE ").append(name).append(" histogram\n");
            series.forEach((labels, h) -> {
                long cumulative = 0;
                for (int i = 0; i < BUCKETS.length; i++) {
                    cumulative += h.buckets[i].sum();
                    out.append(name).append("_bucket{").append(labels).append(",le=\"")
                       .append(BUCKETS[i]).append("\"} ").append(cumulative).append('\n');
                }
                out.append(name).append("_bucket{").append(labels).append(",le=\"+Inf\"} ")
                   .append(h.count.sum()).append('\n');
                out.append(name).append("_sum{").append(labels).append("} ").append(h.sum.sum()).append('\n');
                out.append(name).append("_count{").append(labels).append("} ").append(h.count.sum()).append('\n');
            });
        });
        gauges.forEach((name, value) -> {
            out.append("# TYPE ").append(name).append(" gauge\n");
            out.append(name).append(' ').append(value.getAsDouble()).append('\n');
        });
        return out.toString();
    }
}
```

`LongAdder` is a counter built for many threads incrementing at once: each thread mostly touches its own cell, and `sum()` adds them up on read ([concurrent collections](https://balaji1202.github.io/java.info/concurrent-collections.html) has the background). Bucket counts are stored per bucket and made **cumulative** on output, because that's what the format requires: the `le="0.01"` line counts everything at or below 10 ms.

## Instrumenting the API

The changes in the rest of this article are pieces of `Api.java` and `Worker.java`; [the whole program](#the-whole-program) near the end shows both files complete.

Every request already passes through `wrap` from [the ingestion API](info:ingestion-api), so RED needs two lines there, in the `finally` block:

```java
} finally {
    long nanos = System.nanoTime() - start;
    String route = route(ex);
    int status = ex.getResponseCode();
    METRICS.inc("http_requests_total", "route=\"" + route + "\",code=\"" + status + "\"");
    METRICS.observe("http_request_duration_seconds", "route=\"" + route + "\"", nanos / 1e9);
    Log.info("request", "method", ex.getRequestMethod(), "route", route,
            "status", status, "ms", nanos / 1_000_000);
    ex.close();
}
```

and one more route in `main`, where `sendText` is `send` with a `text/plain` content type:

```java
server.createContext("/metrics", wrap(ex -> sendText(ex, METRICS.scrape())));
```

After five creates, one invalid body, one get and one 404, `curl localhost:8080/metrics` printed (bucket lines removed):

```
# TYPE http_requests_total counter
http_requests_total{route="/jobs",code="201"} 6
http_requests_total{route="/jobs",code="400"} 1
http_requests_total{route="/jobs/{id}",code="200"} 1
http_requests_total{route="/jobs/{id}",code="404"} 1
# TYPE http_request_duration_seconds histogram
http_request_duration_seconds_sum{route="/jobs"} 0.058091167000000006
http_request_duration_seconds_count{route="/jobs"} 7
http_request_duration_seconds_sum{route="/jobs/{id}"} 0.002666249
http_request_duration_seconds_count{route="/jobs/{id}"} 2
# TYPE jobs_oldest_ready_age_seconds gauge
jobs_oldest_ready_age_seconds 0.096034
# TYPE jobs_ready gauge
jobs_ready 6.0
```

(Six `201`s: one more create came from a test with a `traceparent` header, below. The two gauges come from [the queue](#queue-gauges-the-metrics-users-feel), and no worker was running yet, so all six jobs were waiting.)

### Cardinality

Look at the `route` label: a request for `/jobs/9999` is recorded as `/jobs/{id}`. Every distinct combination of label values is a separate time series, stored and indexed separately. With the raw path as a label, every job id would create a new series, forever, and the metrics system would run out of memory.

```warn header="Never put unbounded values in labels"
User ids, raw URLs, error messages, trace ids, email addresses: anything with unlimited values belongs in logs and traces, not in metric labels. Values that come from clients are unbounded even when they look harmless: the worker below records the job `kind`, but only for kinds it knows, and maps everything else to `"unknown"`, because any client can send `{"kind": "<random string>"}`.
```

## Don't forget the workers

The worker has no HTTP API, so without help its numbers would be invisible. It gets a tiny `HttpServer` of its own on `METRICS_PORT` (9091 by default), serving its own registry:

```java
static void startMetricsServer(int port) throws IOException {
    var server = HttpServer.create(new InetSocketAddress(port), 0);
    server.createContext("/metrics", ex -> {
        byte[] body = METRICS.scrape().getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "text/plain; version=0.0.4");
        ex.sendResponseHeaders(200, body.length);
        ex.getResponseBody().write(body);
        ex.close();
    });
    server.start();
}
```

At the end of `run`, it counts each job by outcome (`succeeded`, `retried`, `dead`, `stale` when the fence rejected it, or `unrecorded` when the database couldn't be reached) and records how long it took:

```java
String kind = KINDS.contains(job.kind()) ? job.kind() : "unknown";   // bounded label values
METRICS.inc("jobs_finished_total", "kind=\"" + kind + "\",outcome=\"" + outcome + "\"");
METRICS.observe("job_duration_seconds", "kind=\"" + kind + "\"", (System.nanoTime() - start) / 1e9);
```

`jobs_finished_total{outcome="stale"}` should be close to zero. If it climbs, leases are too short for real pauses: the [fencing](info:workers-leases) is doing its job, but you're paying for wasted work.

## Queue gauges: the metrics users feel

A queue has one question that matters more than any other: **how long until my job runs?** Two gauges answer it, computed from the database each time Prometheus scrapes the API:

```java
METRICS.gauge("jobs_ready", () -> queryNumber("""
        SELECT count(*) FROM jobs WHERE status = 'queued' AND run_at <= now()"""));
METRICS.gauge("jobs_oldest_ready_age_seconds", () -> queryNumber("""
        SELECT coalesce(extract(epoch FROM now() - min(run_at)), 0)
        FROM jobs WHERE status = 'queued' AND run_at <= now()"""));
```

`queryNumber` runs the query with a one-second timeout and returns `NaN` on failure. Both queries only touch queued rows, so they use the small `jobs_runnable` partial index.

```warn header="Gauges run on every scrape"
A gauge's supplier runs each time anyone scrapes `/metrics`. With a 5-second scrape interval and three Prometheus replicas, that's a query every 1.7 seconds, forever. Keep such queries cheap and bounded. That's why there's no "count of dead jobs" gauge here: on a table with a million finished jobs it would scan the table on every scrape. The worker's `jobs_finished_total{outcome="dead"}` counter carries the same information for free.
```

### The diagnosis

We started one worker with only **2 slots** and sent about 8 jobs per second, each sleeping 1 second: four times what the worker can do. Every 3 seconds we read the gauges:

```
t=3 s    jobs_ready 17   oldest 2.2 s
t=6 s    jobs_ready 33   oldest 4.4 s
t=9 s    jobs_ready 50   oldest 6.6 s
t=12 s   jobs_ready 66   oldest 8.9 s
         -- start a second worker with 8 slots --
t=15 s   jobs_ready 59   oldest 7.8 s
t=18 s   jobs_ready 51   oldest 6.8 s
t=21 s   jobs_ready 43   oldest 5.8 s
t=24 s   jobs_ready 36   oldest 4.8 s
t=27 s   jobs_ready 28   oldest 3.8 s
t=30 s   jobs_ready 16   oldest 2.7 s     (submissions stop here)
t=33 s   jobs_ready  0   oldest 0 s
```

The backlog grew by about 6 jobs per second: arrivals minus the capacity of 2. With 10 slots in total, capacity just beat arrivals, and the backlog shrank slowly; once submissions stopped, it drained at full speed.

Now the important part. During the whole outage, `POST /jobs` stayed fast: 216 of the 220 requests to that route took under 5 ms. **An API-latency dashboard would have been green** while users waited longer and longer for their jobs. Queue depth and, above all, the age of the oldest waiting job are the metrics that show it.

## Asking Prometheus

A minimal `prometheus.yml` scraping both processes:

```yaml
global:
  scrape_interval: 5s

scrape_configs:
  - job_name: api
    static_configs:
      - targets: ["host.docker.internal:8080"]
  - job_name: worker
    static_configs:
      - targets: ["host.docker.internal:9091"]
```

```bash
docker run -d --name se-prometheus -p 127.0.0.1:9090:9090 \
    -v "$PWD/prometheus.yml:/etc/prometheus/prometheus.yml:ro" prom/prometheus:v3.17.0
```

(`host.docker.internal` reaches your machine from inside Docker Desktop's containers; on Linux add `--add-host=host.docker.internal:host-gateway`.) Open `localhost:9090` and try the RED queries in **PromQL**, Prometheus's query language. We sent 50 requests per second for a minute, one in ten of them invalid. A typical run on a laptop:

```
# Rate: requests per second, per route
sum by (route) (rate(http_requests_total[1m]))
    -> {route="/jobs"} 50
       {route="/metrics"} 0.2        (Prometheus itself: one scrape every 5 s)
       {route="/jobs/{id}"} 0        (no reads in the last minute)

# Errors: the fraction of requests that failed with 4xx or 5xx
sum(rate(http_requests_total{code=~"4..|5.."}[1m])) / sum(rate(http_requests_total[1m]))
    -> 0.0996        (the one-in-ten invalid bodies)

# Duration: p99 per route, estimated from the buckets
histogram_quantile(0.99, sum by (le, route) (rate(http_request_duration_seconds_bucket[1m])))
    -> {route="/jobs"} 0.00498        (5.0 ms)
```

Those three queries are a RED dashboard. Two things surprised us:

- The 5xx-only version of the error query returned **no data at all**, not zero, because no `code="5xx"` series existed yet. Alerts on such a query never fire, but dashboards show a gap. Append `or vector(0)` where you need a number.
- The histogram's percentile is an **estimate** within a bucket. Almost every request fell into our first bucket, 5 ms or less, so "5.0 ms" only means "somewhere up to 5 ms", interpolated; the true p99 could be 2 ms. Choose bucket boundaries around the numbers you care about, such as your latency goal.

```smart header="Aggregate buckets, never percentiles"
With three API instances, you can't average their three p99s: the result isn't the p99 of anything. Because histograms export bucket counts, Prometheus adds the buckets of all instances first (`sum by (le)`) and computes one true p99 from the total. That's why we export buckets rather than computing percentiles inside the process.
```

## Traces through a queue

A metric says "p99 got slower". A **trace** says which step caused it. A trace is a tree of **spans**, each with a name, a start, a duration and a parent. Inside one process, a tracing library passes the context along for you. Across processes, it travels in an HTTP header: the W3C **`traceparent`**, which looks like this:

```
00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01
version  trace id (16 bytes)       parent span id    flags
```

Our job is created by the API and run later by a worker, in another process, with no HTTP request between them. So the trace context has to travel **through the queue**: we store it with the job.

```sql
ALTER TABLE jobs ADD COLUMN traceparent text;
```

`Trace.java` parses and creates the header:

```java
import java.util.HexFormat;
import java.util.concurrent.ThreadLocalRandom;
import java.util.regex.Pattern;

// W3C Trace Context: traceparent = version-traceid-spanid-flags
record Trace(String traceId, String spanId) {
    private static final Pattern TRACEPARENT =
            Pattern.compile("00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}");

    // Continue the caller's trace if it sent a valid header, otherwise start a new one.
    static Trace childOf(String traceparent) {
        var m = traceparent == null ? null : TRACEPARENT.matcher(traceparent);
        String traceId = m != null && m.matches() ? m.group(1) : randomHex(16);
        return new Trace(traceId, randomHex(8));
    }

    static String parentSpanOf(String traceparent) {
        var m = traceparent == null ? null : TRACEPARENT.matcher(traceparent);
        return m != null && m.matches() ? m.group(2) : null;
    }

    String traceparent() {
        return "00-" + traceId + "-" + spanId + "-01";
    }

    private static String randomHex(int bytes) {
        byte[] b = new byte[bytes];
        ThreadLocalRandom.current().nextBytes(b);
        return HexFormat.of().formatHex(b);
    }
}
```

In `createJob`, the API continues the caller's trace (or starts one), stores its own span's `traceparent` in the new column, and logs the ids:

```java
var trace = Trace.childOf(ex.getRequestHeaders().getFirst("traceparent"));
// ... INSERT ... traceparent = trace.traceparent() ...
Log.info("job submitted", "job", id, "created", created,
        "trace_id", trace.traceId(), "span", trace.spanId());
```

The worker reads the column with the job (the claim's `RETURNING` gains `traceparent`) and starts a child span:

```java
var span = Trace.childOf(job.traceparent());          // same trace id as the API request
Log.info("job started", "worker", NAME, "job", job.id(), "attempt", job.attempt(),
        "trace_id", span.traceId(), "parent_span", Trace.parentSpanOf(job.traceparent()),
        "span", span.spanId());
```

We sent a request with the example `traceparent` header above. The two log lines, from two processes (timestamps and levels removed):

```
api:    {"msg":"job submitted","job":1,"created":true,"trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","span":"2c1317c0bc4b925c"}
worker: {"msg":"job started","worker":"W1","job":1,"attempt":1,"trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","parent_span":"2c1317c0bc4b925c","span":"992cb3b3bf1b1db1"}
```

Same trace id; the worker's span names the API's span as its parent. A log search for that trace id now shows the request, the job, and every retry. A tracing backend such as Jaeger or Tempo would draw them as one tree.

This is hand-rolled to show the mechanism. A real service uses the OpenTelemetry API and SDK, which create spans with timings and export them. The OpenTelemetry Java **agent** can even instrument common libraries without code changes; JDBC calls, for example. Check its list of supported libraries against what you actually use, though, rather than assuming: an agent only instruments what it recognizes, and a plain JDK `HttpServer` is a long way from the Servlet containers and frameworks it's built for.

```smart header="Start the trace in the browser"
If the web or mobile client creates the trace id (or a request id) and sends it as a header, the same id can appear in the client's error report, the API's log and the worker's span. When a customer says "it failed at 3:14", you can follow one id from their screen to the database row.
```

## The whole program

The project from [the ingestion API](info:ingestion-api) gains two files, `Metrics.java` and `Trace.java`, both shown whole above. `Db.java`, `Log.java` and `pom.xml` don't change. Here are `Api.java` and `Worker.java` with every change from this article.

`Api.java`:

```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpHandler;
import com.sun.net.httpserver.HttpServer;
import com.zaxxer.hikari.HikariDataSource;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

public class Api {
    static final ObjectMapper JSON = new ObjectMapper();
    static final int MAX_BODY = 1 << 20;                       // 1 MiB
    static final AtomicBoolean draining = new AtomicBoolean();
    static final Metrics METRICS = new Metrics();
    static HikariDataSource pool;

    interface Handler { void handle(HttpExchange ex) throws Exception; }

    public static void main(String[] args) throws IOException {
        pool = Db.pool("api");
        int port = Integer.parseInt(System.getenv().getOrDefault("PORT", "8080"));

        var server = HttpServer.create(new InetSocketAddress(port), 1024);
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.createContext("/jobs", wrap(Api::jobs));
        server.createContext("/healthz", wrap(ex -> send(ex, 200, "{\"status\":\"ok\"}")));
        server.createContext("/readyz", wrap(Api::ready));
        server.createContext("/metrics", wrap(ex -> sendText(ex, METRICS.scrape())));
        METRICS.gauge("jobs_ready", () -> queryNumber("""
                SELECT count(*) FROM jobs WHERE status = 'queued' AND run_at <= now()"""));
        METRICS.gauge("jobs_oldest_ready_age_seconds", () -> queryNumber("""
                SELECT coalesce(extract(epoch FROM now() - min(run_at)), 0)
                FROM jobs WHERE status = 'queued' AND run_at <= now()"""));
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            Log.info("shutdown: draining");
            draining.set(true);                                // 1. readiness starts failing
            sleepMillis(Long.parseLong(System.getenv().getOrDefault("DRAIN_DELAY_MS", "1000")));
            server.stop(10);                                   // 2. finish in-flight requests, at most 10 s
            pool.close();                                      // 3. release connections
            Log.info("api stopped cleanly");
        }));
        server.start();
        Log.info("api started", "port", port);
    }

    static void jobs(HttpExchange ex) throws Exception {
        String path = ex.getRequestURI().getPath();
        String method = ex.getRequestMethod();
        if (path.equals("/jobs") && method.equals("POST")) {
            createJob(ex);
        } else if (path.matches("/jobs/\\d{1,18}") && method.equals("GET")) {
            getJob(ex, Long.parseLong(path.substring("/jobs/".length())));
        } else {
            send(ex, 404, "{\"error\":\"not found\"}");
        }
    }

    static void send(HttpExchange ex, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(status, bytes.length);
        ex.getResponseBody().write(bytes);
    }

    static void sendText(HttpExchange ex, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "text/plain; version=0.0.4");
        ex.sendResponseHeaders(200, bytes.length);
        ex.getResponseBody().write(bytes);
    }

    // For gauges: one number from the database, or NaN if the query fails or takes over a second.
    static double queryNumber(String sql) {
        try (var c = pool.getConnection(); var ps = c.prepareStatement(sql)) {
            ps.setQueryTimeout(1);
            try (var rs = ps.executeQuery()) {
                return rs.next() ? rs.getDouble(1) : Double.NaN;
            }
        } catch (Exception e) {
            return Double.NaN;
        }
    }

    static void createJob(HttpExchange ex) throws Exception {
        byte[] raw = ex.getRequestBody().readNBytes(MAX_BODY + 1);   // never read an unbounded body
        if (raw.length > MAX_BODY) {
            send(ex, 413, "{\"error\":\"body too large\"}");
            return;
        }
        JsonNode in;
        try {
            in = JSON.readTree(raw);
        } catch (IOException e) {
            in = null;
        }
        if (in == null || !in.path("kind").isTextual() || in.path("kind").asText().isBlank()) {
            send(ex, 400, "{\"error\":\"invalid body: kind is required\"}");
            return;
        }
        String key = ex.getRequestHeaders().getFirst("Idempotency-Key");
        var trace = Trace.childOf(ex.getRequestHeaders().getFirst("traceparent"));

        long id;
        boolean created;
        try (var c = pool.getConnection()) {
            try (var ps = c.prepareStatement("""
                    INSERT INTO jobs (idem_key, kind, payload, run_at, traceparent)
                    VALUES (?, ?, ?::jsonb, now() + make_interval(secs => ?), ?)
                    ON CONFLICT (idem_key) DO NOTHING
                    RETURNING id""")) {
                ps.setString(1, key == null || key.isBlank() ? null : key);
                ps.setString(2, in.get("kind").asText());
                ps.setString(3, in.path("payload").isObject() ? in.get("payload").toString() : "{}");
                ps.setDouble(4, in.path("delay_ms").asDouble(0) / 1000.0);
                ps.setString(5, trace.traceparent());
                try (var rs = ps.executeQuery()) {
                    created = rs.next();
                    id = created ? rs.getLong(1) : -1;
                }
            }
            if (!created) {                                    // the key was seen before
                try (var ps = c.prepareStatement("SELECT id FROM jobs WHERE idem_key = ?")) {
                    ps.setString(1, key);
                    try (var rs = ps.executeQuery()) {
                        rs.next();
                        id = rs.getLong(1);
                    }
                }
            }
        }
        Log.info("job submitted", "job", id, "created", created,
                "trace_id", trace.traceId(), "span", trace.spanId());
        send(ex, created ? 201 : 200, "{\"id\":" + id + ",\"created\":" + created + "}");
    }

    static void getJob(HttpExchange ex, long id) throws Exception {
        try (var c = pool.getConnection();
             var ps = c.prepareStatement(
                     "SELECT id, kind, status, attempts, last_error, result::text FROM jobs WHERE id = ?")) {
            ps.setLong(1, id);
            try (var rs = ps.executeQuery()) {
                if (!rs.next()) {
                    send(ex, 404, "{\"error\":\"not found\"}");
                    return;
                }
                var out = JSON.createObjectNode()
                        .put("id", rs.getLong("id"))
                        .put("kind", rs.getString("kind"))
                        .put("status", rs.getString("status"))
                        .put("attempts", rs.getInt("attempts"))
                        .put("last_error", rs.getString("last_error"));
                String result = rs.getString("result");
                out.set("result", result == null ? null : JSON.readTree(result));   // null becomes JSON null
                send(ex, 200, JSON.writeValueAsString(out));
            }
        }
    }

    static HttpHandler wrap(Handler h) {
        return ex -> {
            long start = System.nanoTime();
            try {
                h.handle(ex);
            } catch (Exception e) {
                Log.error("handler failed", "path", ex.getRequestURI().getPath(), "error", e.toString());
                if (ex.getResponseCode() == -1) send(ex, 500, "{\"error\":\"internal\"}");
            } finally {
                long nanos = System.nanoTime() - start;
                String route = route(ex);
                int status = ex.getResponseCode();
                METRICS.inc("http_requests_total", "route=\"" + route + "\",code=\"" + status + "\"");
                METRICS.observe("http_request_duration_seconds", "route=\"" + route + "\"", nanos / 1e9);
                Log.info("request", "method", ex.getRequestMethod(), "route", route,
                        "status", status, "ms", nanos / 1_000_000);
                ex.close();
            }
        };
    }

    // A fixed set of route names: never the raw path, which contains ids.
    static String route(HttpExchange ex) {
        String p = ex.getRequestURI().getPath();
        return p.startsWith("/jobs/") ? "/jobs/{id}" : p;
    }

    static void ready(HttpExchange ex) throws IOException {
        if (draining.get()) {
            send(ex, 503, "{\"status\":\"draining\"}");
            return;
        }
        try (var c = pool.getConnection()) {
            if (!c.isValid(1)) throw new IOException("connection not valid");
            send(ex, 200, "{\"status\":\"ready\"}");
        } catch (Exception e) {
            send(ex, 503, "{\"status\":\"database unavailable\"}");
        }
    }

    static void sleepMillis(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
```

`Worker.java`:

```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import com.zaxxer.hikari.HikariDataSource;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

public class Worker {
    static final ObjectMapper JSON = new ObjectMapper();
    static final Metrics METRICS = new Metrics();
    static final Set<String> KINDS = Set.of("sleep", "flaky", "poison");   // the kinds handle() knows
    static HikariDataSource pool;

    public static void main(String[] args) throws InterruptedException, IOException {
        pool = Db.pool("worker");
        startMetricsServer(Integer.parseInt(env("METRICS_PORT", "9091")));
        var slots = new ArrayList<Thread>();
        for (int i = 0; i < SLOTS; i++) {
            slots.add(Thread.ofVirtual().start(Worker::slotLoop));
        }
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            Log.info("worker draining", "worker", NAME);
            stopping.set(true);                       // slots stop claiming new jobs
            for (Thread t : slots) {
                try { t.join(); } catch (InterruptedException e) { return; }
            }
            pool.close();
            Log.info("worker stopped cleanly", "worker", NAME);
        }));
        Log.info("worker started", "worker", NAME, "slots", SLOTS, "lease_s", LEASE_SECONDS);
        for (Thread t : slots) t.join();              // virtual threads don't keep the JVM alive; main must wait
    }

    static void startMetricsServer(int port) throws IOException {
        var server = HttpServer.create(new InetSocketAddress(port), 0);
        server.createContext("/metrics", ex -> {
            byte[] body = METRICS.scrape().getBytes(StandardCharsets.UTF_8);
            ex.getResponseHeaders().set("Content-Type", "text/plain; version=0.0.4");
            ex.sendResponseHeaders(200, body.length);
            ex.getResponseBody().write(body);
            ex.close();
        });
        server.start();
    }

    static String env(String name, String fallback) {
        return System.getenv().getOrDefault(name, fallback);
    }

    static void sleepQuietly(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }

    static final String NAME = env("WORKER_NAME", "worker-" + UUID.randomUUID().toString().substring(0, 8));
    static final double LEASE_SECONDS = Double.parseDouble(env("LEASE_SECONDS", "10"));
    static final int SLOTS = Integer.parseInt(env("SLOTS", "4"));
    static final AtomicBoolean stopping = new AtomicBoolean();

    record Job(long id, String kind, JsonNode payload, int attempt, int maxAttempts, String traceparent) {}

    static void slotLoop() {
        while (!stopping.get()) {
            try {
                Job job = claim();
                if (job == null) {
                    Thread.sleep(200 + ThreadLocalRandom.current().nextInt(200));   // idle: poll with jitter
                } else {
                    run(job);
                }
            } catch (InterruptedException e) {
                return;
            } catch (Exception e) {
                Log.error("slot error", "worker", NAME, "error", e.toString());
                sleepQuietly(1000);
            }
        }
    }

    static Job claim() throws SQLException, IOException {
        try (var c = pool.getConnection(); var ps = c.prepareStatement("""
                WITH claimed AS (
                    UPDATE jobs
                    SET status = 'running', attempts = attempts + 1, lease_owner = ?,
                        lease_until = now() + make_interval(secs => ?), updated_at = now()
                    WHERE id = (
                        SELECT id FROM jobs
                        WHERE (status = 'queued' AND run_at <= now())
                           OR (status = 'running' AND lease_until < now())
                        ORDER BY run_at
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1)
                    RETURNING id, kind, payload::text, attempts, max_attempts, traceparent),
                run AS (
                    INSERT INTO runs (job_id, attempt, worker)
                    SELECT id, attempts, ? FROM claimed)
                SELECT * FROM claimed""")) {
            ps.setString(1, NAME);
            ps.setDouble(2, LEASE_SECONDS);
            ps.setString(3, NAME);
            try (var rs = ps.executeQuery()) {
                if (!rs.next()) return null;
                return new Job(rs.getLong(1), rs.getString(2), JSON.readTree(rs.getString(3)),
                        rs.getInt(4), rs.getInt(5), rs.getString(6));
            }
        }
    }

    static void heartbeat(Job job, FutureTask<String> task, CountDownLatch done) {
        long periodMillis = (long) (LEASE_SECONDS * 1000 / 3);
        try {
            while (!done.await(periodMillis, TimeUnit.MILLISECONDS)) {
                try {
                    if (!renew(job)) {
                        Log.warn("lease lost: another worker owns this job now",
                                "worker", NAME, "job", job.id(), "attempt", job.attempt());
                        task.cancel(true);            // interrupt the handler: stop wasting work
                        return;
                    }
                } catch (SQLException e) {
                    Log.warn("heartbeat failed", "job", job.id(), "error", e.toString());
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    static boolean renew(Job job) throws SQLException {
        try (var c = pool.getConnection(); var ps = c.prepareStatement("""
                UPDATE jobs SET lease_until = now() + make_interval(secs => ?)
                WHERE id = ? AND lease_owner = ? AND attempts = ? AND status = 'running'""")) {
            ps.setDouble(1, LEASE_SECONDS);
            ps.setLong(2, job.id());
            ps.setString(3, NAME);
            ps.setInt(4, job.attempt());
            return ps.executeUpdate() == 1;
        }
    }

    static void run(Job job) throws InterruptedException {
        long start = System.nanoTime();
        var span = Trace.childOf(job.traceparent());          // same trace id as the API request
        Log.info("job started", "worker", NAME, "job", job.id(), "attempt", job.attempt(),
                "trace_id", span.traceId(), "parent_span", Trace.parentSpanOf(job.traceparent()),
                "span", span.spanId());
        var task = new FutureTask<>(() -> handle(job));
        Thread.ofVirtual().start(task);
        var done = new CountDownLatch(1);
        Thread.ofVirtual().start(() -> heartbeat(job, task, done));

        String result = null;
        String error = null;
        try {
            result = task.get();
        } catch (CancellationException e) {
            error = "lease lost";
        } catch (ExecutionException e) {
            error = String.valueOf(e.getCause().getMessage());
        } finally {
            done.countDown();                         // stops the heartbeat
        }
        String outcome = "stale";
        try {
            if (error == null && succeed(job, result)) {
                outcome = "succeeded";
                Log.info("job succeeded", "worker", NAME, "job", job.id(), "attempt", job.attempt());
            } else if (error == null) {
                Log.warn("stale worker rejected: result discarded", "worker", NAME, "job", job.id(), "attempt", job.attempt());
            } else {
                String status = fail(job, error);
                if (status == null) {
                    Log.warn("stale worker rejected: result discarded", "worker", NAME, "job", job.id(), "attempt", job.attempt());
                } else {
                    outcome = status.equals("dead") ? "dead" : "retried";
                    Log.info("job failed", "worker", NAME, "job", job.id(), "attempt", job.attempt(), "status", status, "error", error);
                }
            }
        } catch (SQLException e) {
            Log.error("could not record outcome", "worker", NAME, "job", job.id(), "error", e.toString());
            outcome = "unrecorded";
        }
        String kind = KINDS.contains(job.kind()) ? job.kind() : "unknown";   // bounded label values
        METRICS.inc("jobs_finished_total", "kind=\"" + kind + "\",outcome=\"" + outcome + "\"");
        METRICS.observe("job_duration_seconds", "kind=\"" + kind + "\"", (System.nanoTime() - start) / 1e9);
    }

    // Fenced: only the current attempt may complete the job.
    static boolean succeed(Job job, String result) throws SQLException {
        try (var c = pool.getConnection(); var ps = c.prepareStatement("""
                UPDATE jobs
                SET status = 'succeeded', result = ?::jsonb, lease_owner = NULL, lease_until = NULL,
                    updated_at = now()
                WHERE id = ? AND lease_owner = ? AND attempts = ? AND status = 'running'""")) {
            ps.setString(1, result);
            ps.setLong(2, job.id());
            ps.setString(3, NAME);
            ps.setInt(4, job.attempt());
            return ps.executeUpdate() == 1;      // 0 rows: we're a stale worker, the result is discarded
        }
    }

    static String fail(Job job, String error) throws SQLException {
        double backoff = Math.min(60, Math.pow(2, job.attempt()));               // 2, 4, 8, ... at most 60 s
        double delay = ThreadLocalRandom.current().nextDouble(backoff);          // full jitter
        try (var c = pool.getConnection(); var ps = c.prepareStatement("""
                UPDATE jobs
                SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END,
                    run_at = now() + make_interval(secs => ?),
                    last_error = ?, lease_owner = NULL, lease_until = NULL, updated_at = now()
                WHERE id = ? AND lease_owner = ? AND attempts = ? AND status = 'running'
                RETURNING status""")) {
            ps.setDouble(1, delay);
            ps.setString(2, error);
            ps.setLong(3, job.id());
            ps.setString(4, NAME);
            ps.setInt(5, job.attempt());
            try (var rs = ps.executeQuery()) {
                return rs.next() ? rs.getString(1) : null;        // null: fenced out
            }
        }
    }

    static String handle(Job job) throws Exception {
        return switch (job.kind()) {
            case "sleep" -> {
                long ms = job.payload().path("ms").asLong(100);
                Thread.sleep(ms);
                yield "{\"slept_ms\":" + ms + "}";
            }
            case "flaky" -> {
                if (ThreadLocalRandom.current().nextBoolean()) throw new IOException("flaky failure");
                yield "{\"ok\":true}";
            }
            case "poison" -> throw new IllegalStateException("poison job always fails");
            default -> throw new IllegalArgumentException("unknown kind: " + job.kind());
        };
    }
}
```

Add the column, build, and start the API and a worker, each in its own terminal:

```bash
docker exec se-postgres psql -U postgres -d scheduler -c "ALTER TABLE jobs ADD COLUMN traceparent text"
mvn -q package dependency:copy-dependencies
export DATABASE_URL=jdbc:postgresql://localhost:5432/scheduler    # PGPASSWORD comes from your .env
java -cp "target/classes:target/dependency/*" Api
WORKER_NAME=W1 java -cp "target/classes:target/dependency/*" Worker      # metrics on port 9091
```

A second worker on the same machine needs its own port: `METRICS_PORT=9092`.

## Alert on symptoms

Page a human for what users feel, and for nothing else:

- the error ratio above a threshold for several minutes;
- p99 latency above the goal for several minutes;
- the **oldest waiting job** older than the product promises;
- dead jobs increasing.

High CPU on its own isn't a page: it might be fine. Every alert should name the first thing the person paged should do. [SLOs](info:slos) turns this into error budgets, and [Runbooks and on-call](info:runbooks-on-call) into a practice.

```warn
`/metrics` describes your system's internals. Don't expose it to the internet: serve it on an internal port or network only.
```

## Summary

- Logs say what happened, metrics say how the system is doing, traces say where the time went.
- RED: rate, errors and duration, with duration as a distribution (p50, p99), never an average.
- Counters only rise, gauges go both ways, histograms export buckets that can be summed across instances.
- Never put unbounded values (ids, raw paths, client-supplied strings) into labels.
- Workers need metrics too, and a queue's key metrics are depth and the age of the oldest waiting job: they showed an outage the API latency didn't.
- Carry trace context through the queue by storing `traceparent` with the job.
- Alert on symptoms users feel.
