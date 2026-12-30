# The ingestion API

An API endpoint parses JSON, validates it, returns a status code, and handles errors. The first half of this article does that in plain Java. The second half is what tutorials usually skip and production needs: **idempotent creation**, **structured logs**, **health probes** and **graceful shutdown**.

A server doesn't run forever: deploys stop it and start a new one. A server that's killed in the middle of requests drops them, and during deploys that happens all the time unless you design for it.

We're implementing the API half of [the scheduler's RFC](info:capstone-rfc).

## The project

```
scheduler/
├── pom.xml
├── schema.sql
└── src/main/java/
    ├── Api.java       the HTTP server
    ├── Db.java        the connection pool
    └── Log.java       JSON log lines
```

The dependencies, in `pom.xml` (see [Maven](https://balaji1202.github.io/java.info/maven.html) if a POM is new to you):

```xml
<properties>
    <maven.compiler.release>25</maven.compiler.release>
</properties>

<dependencies>
    <dependency>
        <groupId>org.postgresql</groupId>
        <artifactId>postgresql</artifactId>
        <version>42.7.15</version>
    </dependency>
    <dependency>
        <groupId>com.zaxxer</groupId>
        <artifactId>HikariCP</artifactId>
        <version>7.1.0</version>
    </dependency>
    <dependency>
        <groupId>com.fasterxml.jackson.core</groupId>
        <artifactId>jackson-databind</artifactId>
        <version>2.23.1</version>
    </dependency>
    <dependency>
        <groupId>org.slf4j</groupId>
        <artifactId>slf4j-simple</artifactId>
        <version>2.0.17</version>
    </dependency>
</dependencies>
```

The JDBC driver and HikariCP are covered in java.info's [JDBC](https://balaji1202.github.io/java.info/jdbc.html) and [connection pool](https://balaji1202.github.io/java.info/connection-pool.html) articles, and Jackson in [JSON](https://balaji1202.github.io/java.info/json.html). `slf4j-simple` only gives HikariCP somewhere to print its own startup messages.

### The schema

Create a database in the `se-postgres` container from [Setup](info:setup):

```bash
docker exec -it se-postgres psql -U postgres -c "CREATE DATABASE scheduler"
docker exec -i se-postgres psql -U postgres -d scheduler < schema.sql
```

`schema.sql` is the data model from the RFC:

```sql
CREATE TABLE IF NOT EXISTS jobs (
    id           bigserial PRIMARY KEY,
    idem_key     text UNIQUE,
    kind         text NOT NULL,
    payload      jsonb NOT NULL DEFAULT '{}',
    status       text NOT NULL DEFAULT 'queued'
                 CHECK (status IN ('queued', 'running', 'succeeded', 'dead')),
    attempts     int NOT NULL DEFAULT 0,
    max_attempts int NOT NULL DEFAULT 5,
    run_at       timestamptz NOT NULL DEFAULT now(),
    lease_owner  text,
    lease_until  timestamptz,
    last_error   text,
    result       jsonb,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS jobs_runnable ON jobs (run_at)
    WHERE status IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS runs (
    job_id     bigint NOT NULL REFERENCES jobs (id),
    attempt    int NOT NULL,
    worker     text NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, attempt)
);
```

The lease columns and the `runs` table are for the workers in [the next article](info:workers-leases). The partial index `jobs_runnable` is the one [the load test](info:load-test) puts to the test.

## Configuration from the environment

The database URL, the password and the pool size differ between your laptop, CI and production, so they come from environment variables, never from code. `Db.java`:

```java
import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;

final class Db {
    static HikariDataSource pool(String name) {
        var env = System.getenv();
        var cfg = new HikariConfig();
        cfg.setPoolName(name);
        cfg.setJdbcUrl(env.getOrDefault("DATABASE_URL", "jdbc:postgresql://localhost:5432/scheduler"));
        cfg.setUsername(env.getOrDefault("DATABASE_USER", "postgres"));
        cfg.setPassword(env.get("PGPASSWORD"));
        cfg.setMaximumPoolSize(Integer.parseInt(env.getOrDefault("POOL_SIZE", "10")));
        cfg.setConnectionTimeout(Long.parseLong(env.getOrDefault("POOL_TIMEOUT_MS", "5000")));
        return new HikariDataSource(cfg);
    }
}
```

`PGPASSWORD` is the variable your `.env` file from Setup already exports. `POOL_TIMEOUT_MS` is how long a request waits for a free connection before giving up. Remember it: the load test runs straight into it.

## Structured logs

A log line like `user 42 failed` is for humans. A **structured** log line is a JSON object with fixed field names, one per line, so a log system can filter and count: "all lines where `route` is `/jobs` and `status` is 500". `Log.java`:

```java
import com.fasterxml.jackson.databind.ObjectMapper;
import java.time.Instant;

final class Log {
    private static final ObjectMapper JSON = new ObjectMapper();

    static void info(String msg, Object... fields)  { write("INFO", msg, fields); }
    static void warn(String msg, Object... fields)  { write("WARN", msg, fields); }
    static void error(String msg, Object... fields) { write("ERROR", msg, fields); }

    private static void write(String level, String msg, Object... fields) {
        var line = JSON.createObjectNode()
                .put("ts", Instant.now().toString())
                .put("level", level)
                .put("msg", msg);
        for (int i = 0; i + 1 < fields.length; i += 2) {
            line.putPOJO(String.valueOf(fields[i]), fields[i + 1]);
        }
        System.out.println(line);   // one JSON object per line, to stdout
    }
}
```

`Log.info("request", "route", "/jobs", "status", 201, "ms", 3)` prints:

```
{"ts":"2026-12-30T04:11:30.983998Z","level":"INFO","msg":"request","route":"/jobs","status":201,"ms":3}
```

Three habits matter more than the library: log to **stdout** (the platform collects it; files inside a container get lost), **one line per event**, and **never log secrets or whole request bodies**. In a larger codebase you'd use SLF4J with a JSON encoder, as java.info's [logging](https://balaji1202.github.io/java.info/logging.html) article shows; the habits are the same.

## The server

`Api.java` is shown in pieces through the rest of the article. Each piece after this first one is a method that goes inside the class, before its closing `}`. It starts with these imports:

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
```

Then the class, its fields and `main`:

```java
public class Api {
    static final ObjectMapper JSON = new ObjectMapper();
    static final int MAX_BODY = 1 << 20;                       // 1 MiB
    static final AtomicBoolean draining = new AtomicBoolean();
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
        // ... the shutdown hook, shown below ...
        server.start();
        Log.info("api started", "port", port);
    }
```

```warn header="Always set an executor"
Without `setExecutor`, `HttpServer` runs every handler on **one thread**: a request that waits 200 ms on the database blocks every other request for 200 ms. A virtual thread per request (see [The C10k problem](info:c10k)) makes blocking JDBC calls cheap.
```

A context like `/jobs` matches every path that starts with `/jobs`, so one method routes both operations:

```java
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
```

## Creating a job, idempotently

A client sends `POST /jobs`, the network drops the response, and the client retries. Without protection, that's two jobs, and two emails. The client prevents it by sending an `Idempotency-Key` header, the idea from [Reliability patterns](info:reliability-patterns). The server's job is to make sure one key creates one job, even when two requests with the same key arrive at the same instant:

```java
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

    long id;
    boolean created;
    try (var c = pool.getConnection()) {
        try (var ps = c.prepareStatement("""
                INSERT INTO jobs (idem_key, kind, payload, run_at)
                VALUES (?, ?, ?::jsonb, now() + make_interval(secs => ?))
                ON CONFLICT (idem_key) DO NOTHING
                RETURNING id""")) {
            ps.setString(1, key == null || key.isBlank() ? null : key);
            ps.setString(2, in.get("kind").asText());
            ps.setString(3, in.path("payload").isObject() ? in.get("payload").toString() : "{}");
            ps.setDouble(4, in.path("delay_ms").asDouble(0) / 1000.0);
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
    send(ex, created ? 201 : 200, "{\"id\":" + id + ",\"created\":" + created + "}");
}
```

The details that make it correct:

- **The unique constraint decides, not the code.** `ON CONFLICT (idem_key) DO NOTHING` means only one transaction can insert a given key. A second, concurrent insert with the same key *waits* for the first to commit, then inserts nothing and returns no row.
- **The lookup is a separate statement.** It's tempting to combine the insert and the select into one query. But a single statement works from one snapshot, which can't yet see the other transaction's row, so the combined query can return nothing at all. A new statement takes a new snapshot and sees the committed row. This is [read committed isolation](info:isolation) at work.
- **No key means no deduplication.** A missing header becomes SQL `NULL`, and a unique column allows any number of `NULL`s.
- **The body is capped.** `readNBytes(MAX_BODY + 1)` reads at most one byte more than the limit, which is enough to know the body is too large without reading all of it.

```warn header="Check-then-insert is a race"
The obvious version, "`SELECT` the key; if it's missing, `INSERT`", fails under concurrency: two requests both see "missing" and both insert. Whenever correctness depends on "only one", let a unique constraint enforce it.
```

`getJob` is an ordinary `SELECT` that returns the status, attempts, last error and result as JSON, or `404`:

```java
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
```

## One place for errors and logs

Every handler goes through one wrapper. It catches any exception, returns a generic `500`, and logs one line per request:

```java
static HttpHandler wrap(Handler h) {
    return ex -> {
        long start = System.nanoTime();
        try {
            h.handle(ex);
        } catch (Exception e) {
            Log.error("handler failed", "path", ex.getRequestURI().getPath(), "error", e.toString());
            if (ex.getResponseCode() == -1) send(ex, 500, "{\"error\":\"internal\"}");
        } finally {
            long ms = (System.nanoTime() - start) / 1_000_000;
            Log.info("request", "method", ex.getRequestMethod(), "route", route(ex),
                    "status", ex.getResponseCode(), "ms", ms);
            ex.close();
        }
    };
}

// A fixed set of route names: never the raw path, which contains ids.
static String route(HttpExchange ex) {
    String p = ex.getRequestURI().getPath();
    return p.startsWith("/jobs/") ? "/jobs/{id}" : p;
}
```

`getResponseCode()` is `-1` until a response has been sent, which tells the wrapper whether a `500` can still go out. Without the wrapper, an exception that escapes a `com.sun.net.httpserver` handler can leave the client waiting until it times out. And the `500` body is deliberately vague: exception messages and stack traces belong in the log, not in a response that might reach an attacker.

The `route` helper looks like a detail now; in [Observability](info:observability-red) it keeps the metrics system alive.

## Liveness and readiness

Platforms like Kubernetes ask a service two different questions:

- **Liveness (`/healthz`): is the process alive?** If not, restart it. Keep this check trivial.
- **Readiness (`/readyz`): can you take traffic right now?** If not, stop sending requests, but don't restart. This is where dependencies like the database are checked.

```java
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
```

```warn header="Don't check the database in liveness"
If `/healthz` checked the database, a brief database slowdown would make *every* instance fail liveness at once, and the platform would restart all of them together, turning a blip into an outage. Dependencies belong in readiness only. [Probes and rollouts](info:probes-rollouts) shows how Kubernetes uses each one.
```

## Graceful shutdown

When a deploy replaces an instance, the platform sends **`SIGTERM`**, waits for a grace period (30 seconds by default in Kubernetes), then sends `SIGKILL`. A server that ignores `SIGTERM` is killed in the middle of requests. The right sequence is:

1. Catch `SIGTERM`.
2. Make readiness fail, so the load balancer stops sending new requests. Load balancers take a moment to notice, so wait a second.
3. Stop accepting connections, and let in-flight requests finish, up to a deadline.
4. Close the pool and exit.

The JVM runs **shutdown hooks** when it receives `SIGTERM` (or `Ctrl+C`), so step 1 comes for free:

```java
Runtime.getRuntime().addShutdownHook(new Thread(() -> {
    Log.info("shutdown: draining");
    draining.set(true);                                // 1. readiness starts failing
    sleepMillis(Long.parseLong(System.getenv().getOrDefault("DRAIN_DELAY_MS", "1000")));
    server.stop(10);                                   // 2. finish in-flight requests, at most 10 s
    pool.close();                                      // 3. release connections
    Log.info("api stopped cleanly");
}));
```

The hook goes in `main`, in place of the comment, before `server.start()`. `server.stop(10)` closes the listening socket, then waits until running exchanges finish, or 10 seconds pass. `sleepMillis` is a small helper, the last method of the class:

```java
static void sleepMillis(long ms) {
    try {
        Thread.sleep(ms);
    } catch (InterruptedException e) {
        Thread.currentThread().interrupt();
    }
}
```

```warn header="Shutdown hooks run concurrently, and briefly"
All hooks start at once, on their own threads, while the rest of the program still runs, and logging frameworks may already be shutting down. Keep a hook short, log with plain `System.out`, and don't assume other components are still alive. And the JVM only runs hooks if it actually receives the signal: [Containers](info:containerize) shows a common way that goes wrong.
```

## Try it

Build and start the API:

```bash
mvn -q package dependency:copy-dependencies
export DATABASE_URL=jdbc:postgresql://localhost:5432/scheduler    # PGPASSWORD comes from your .env
java -cp "target/classes:target/dependency/*" Api
```

Then exercise it with `curl`:

```bash
curl -i -X POST localhost:8080/jobs -H 'Idempotency-Key: order-42' \
     -d '{"kind":"sleep","payload":{"ms":3000}}'
```

What we got, request by request:

```
POST, Idempotency-Key: order-42   -> 201 {"id":1,"created":true}
same request again                -> 200 {"id":1,"created":false}
POST {"nope":1}                   -> 400 {"error":"invalid body: kind is required"}
POST not json                     -> 400 {"error":"invalid body: kind is required"}
GET /jobs/1                       -> 200 {"id":1,"kind":"sleep","status":"queued","attempts":0,"last_error":null,"result":null}
GET /jobs/999                     -> 404 {"error":"not found"}
POST with a 2 MB body             -> 413 {"error":"body too large"}
GET /healthz                      -> 200 {"status":"ok"}
GET /readyz                       -> 200 {"status":"ready"}
```

And the race: 20 concurrent `POST`s with the same key (task 1 asks you to write that test):

```
19 x 200, 1 x 201, and exactly 1 row with idem_key = 'order-77'
```

The guarantee comes from the database's unique constraint, so it holds no matter how many API instances you run.

Finally, shutdown. We added a temporary `/slow` route that sleeps 3 seconds, started a request to it, sent `kill -TERM` half a second later, and called `/readyz` during the drain. The log:

```
{"ts":"2026-12-30T04:11:45.871093Z","level":"INFO","msg":"shutdown: draining"}
{"ts":"2026-12-30T04:11:46.094067Z","level":"INFO","msg":"request","method":"GET","route":"/readyz","status":503,"ms":9}
{"ts":"2026-12-30T04:11:48.378533Z","level":"INFO","msg":"request","method":"GET","route":"/slow","status":200,"ms":3001}
{"ts":"2026-12-30T04:11:48.381678Z","level":"INFO","msg":"api stopped cleanly"}
```

Readiness failed straight away, the in-flight request still completed with `200`, and only then did the server stop. The process exited with code 143, which is 128 + 15 (`SIGTERM`): normal for a process stopped by a signal.

## Summary

- Configuration (URLs, passwords, pool sizes) comes from the environment.
- Log one JSON object per line to stdout; never log secrets.
- Give `HttpServer` an executor: virtual threads make blocking JDBC cheap.
- Idempotent creation: a unique key with `ON CONFLICT DO NOTHING`, then a separate lookup. Never check-then-insert.
- Cap request bodies, and route every handler through one wrapper that logs and hides internal errors.
- Liveness is trivial; readiness checks dependencies and fails during shutdown.
- Graceful shutdown: fail readiness, wait, finish in-flight requests with a deadline, close resources.
