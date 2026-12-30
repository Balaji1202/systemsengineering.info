# Resumable streams

Some apps run a long job for the user: an import, a report, an AI agent working through a task. The user starts it, watches the progress bar, closes the laptop, opens it on the train, and expects the bar to pick up where it was. That only works if the job's progress lives **on the server, as a numbered log**, separate from any one connection. Here we build the backend for that journey: a user starts a **long-running job**, watches its progress, loses the connection, comes back, maybe cancels, and trusts that nothing was lost, repeated, or left running.

The kind of job doesn't change the shape. We combine two earlier ideas, the numbered event log from [Server-sent events](info:server-sent-events) and the bounded, pull-based delivery from [WebSockets and backpressure](info:websockets-backpressure), and make the log durable in PostgreSQL.

## What "works" means

Write the requirements as tests before writing code. For a run:

1. **Ordered streaming.** A client sees events in order, with increasing ids.
2. **Resume.** A client disconnected after any event N, reconnecting with `Last-Event-ID: N`, ends up with every event exactly once: no gaps, no duplicates.
3. **Independence.** If every client disconnects, the run still completes, and a new client sees the full history.
4. **Cancel.** `POST /runs/{id}/cancel` stops the run within a bounded time, including the step in progress, and no step runs after it.
5. **One ending.** Every run ends with exactly one final event, even when "finish" and "cancel" happen at the same moment.
6. **Survives a server restart.** The history survives; and a run whose worker died is eventually marked failed rather than "running" forever.
7. **Bounded memory.** A client that reads slowly makes nothing pile up on the server.

## The design

**A run is a state machine.** It starts `queued`, becomes `running`, and ends in exactly one of `succeeded`, `failed` or `cancelled`. Final states are final.

![The states of a run](resumable-streams-states.svg)

**The event log is a table.** Each event has the run's id and a sequence number, 1, 2, 3, assigned by the database. The SSE endpoint only reads from it.

**State changes are conditional updates.** Every transition is an `UPDATE ... WHERE status = <the state we expect>`. If two things race, say the run finishing and a user cancelling, both try their update; PostgreSQL runs them one after the other on that row, and only the first finds the status it expects. The other updates zero rows and knows it lost. This is the same compare-and-set idea as optimistic locking ([Optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html)).

**Appending an event and changing state happen in one transaction.** The `UPDATE` that checks the state also hands out the next sequence number, and the `INSERT` of the event follows in the same transaction. So an event exists if and only if the state change it describes happened. A worker whose run was cancelled can't append another event: its `UPDATE ... WHERE status = 'running'` finds nothing.

The schema:

```sql
CREATE TABLE IF NOT EXISTS runs (
    id          bigserial PRIMARY KEY,
    status      text   NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
    last_seq    int    NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS run_events (
    run_id      bigint NOT NULL REFERENCES runs(id),
    seq         int    NOT NULL,
    type        text   NOT NULL,
    data        text   NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, seq)
);
```

`last_seq` is the per-run counter. A database-wide sequence would also give increasing ids, but with gaps, and per-run numbers starting at 1 make the tests simple.

## The server

The server uses only the JDK and the PostgreSQL JDBC driver. If JDBC is new to you, read [JDBC](https://balaji1202.github.io/java.info/jdbc.html) first. In a Maven project the driver is:

```xml
<dependency>
    <groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId>
    <version>42.7.15</version>
</dependency>
```

For a single file, download the jar from Maven Central and put it on the class path. Save `RunServer.java`:

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;

public class RunServer {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/postgres");
    static final String USER = System.getenv().getOrDefault("PGUSER", "postgres");
    static final String PASSWORD = System.getenv("PGPASSWORD");
    static final Map<Long, Thread> workers = new ConcurrentHashMap<>();   // run id -> thread doing the work

    public static void main(String[] args) throws Exception {
        int port = Integer.parseInt(System.getenv().getOrDefault("PORT", "8080"));
        var server = HttpServer.create(new InetSocketAddress(port), 100);
        server.createContext("/runs", RunServer::route);
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println("listening on " + port);
    }

    static Connection db() throws SQLException {
        return DriverManager.getConnection(URL, USER, PASSWORD);
    }

    static void route(HttpExchange ex) throws IOException {
        String[] path = ex.getRequestURI().getPath().split("/");   // "", "runs", id, action
        String method = ex.getRequestMethod();
        try {
            if (method.equals("POST") && path.length == 2) {
                startRun(ex);
            } else if (method.equals("GET") && path.length == 4 && path[3].equals("events")) {
                streamEvents(ex, Long.parseLong(path[2]));
            } else if (method.equals("POST") && path.length == 4 && path[3].equals("cancel")) {
                cancel(ex, Long.parseLong(path[2]));
            } else {
                reply(ex, 404, "{\"error\":\"not found\"}");
            }
        } catch (SQLException | NumberFormatException e) {
            reply(ex, 500, "{\"error\":\"" + e.getClass().getSimpleName() + "\"}");
        }
    }

    // ---- the event log ------------------------------------------------------------

    // Appends one event, but only while the run is in an allowed state. The UPDATE both
    // checks the state and hands out the next sequence number, in the same transaction
    // as the INSERT. Returns false if the run has left that state (for example, cancelled).
    static boolean append(Connection c, long run, String type, String data,
                          String requiredStatus, String newStatus) throws SQLException {
        c.setAutoCommit(false);
        try (var next = c.prepareStatement("""
                UPDATE runs SET last_seq = last_seq + 1, status = ?
                WHERE id = ? AND status = ANY (string_to_array(?, ','))
                RETURNING last_seq""")) {
            next.setString(1, newStatus);
            next.setLong(2, run);
            next.setString(3, requiredStatus);
            var rs = next.executeQuery();
            if (!rs.next()) {
                c.rollback();
                return false;
            }
            try (var insert = c.prepareStatement(
                    "INSERT INTO run_events (run_id, seq, type, data) VALUES (?, ?, ?, ?)")) {
                insert.setLong(1, run);
                insert.setInt(2, rs.getInt(1));
                insert.setString(3, type);
                insert.setString(4, data);
                insert.executeUpdate();
            }
            c.commit();
            return true;
        } catch (SQLException e) {
            c.rollback();
            throw e;
        } finally {
            c.setAutoCommit(true);
        }
    }

    // ---- POST /runs ---------------------------------------------------------------

    static void startRun(HttpExchange ex) throws IOException, SQLException {
        long run;
        try (var c = db(); var st = c.prepareStatement("INSERT INTO runs DEFAULT VALUES RETURNING id")) {
            var rs = st.executeQuery();
            rs.next();
            run = rs.getLong(1);
        }
        Thread worker = Thread.ofVirtual().unstarted(() -> work(run));
        workers.put(run, worker);
        worker.start();
        reply(ex, 201, "{\"run\":" + run + "}");
    }

    static void work(long run) {
        try (var c = db()) {
            if (!append(c, run, "started", "{}", "queued", "running")) return;
            for (int step = 1; step <= 20; step++) {
                Thread.sleep(100 + (step % 4) * 50);                   // one step of real work
                String data = "{\"step\":" + step + ",\"of\":20}";
                if (!append(c, run, "progress", data, "running", "running")) {
                    return;                                             // cancelled meanwhile: stop
                }
            }
            append(c, run, "done", "{\"status\":\"succeeded\"}", "running", "succeeded");
        } catch (InterruptedException e) {
            // cancel interrupted the step in progress; cancel() already wrote the final event
        } catch (SQLException e) {
            System.err.println("run " + run + " failed: " + e.getMessage());
        } finally {
            workers.remove(run);
        }
    }

    // ---- POST /runs/{id}/cancel -----------------------------------------------------

    static void cancel(HttpExchange ex, long run) throws IOException, SQLException {
        boolean cancelled;
        try (var c = db()) {
            cancelled = append(c, run, "done", "{\"status\":\"cancelled\"}", "queued,running", "cancelled");
        }
        Thread worker = workers.get(run);
        if (cancelled && worker != null) worker.interrupt();           // stop the step in progress too
        // Cancelling a finished run is not an error: the answer is the same every time.
        reply(ex, 200, "{\"cancelled\":" + cancelled + "}");
    }

    // ---- GET /runs/{id}/events ------------------------------------------------------

    static void streamEvents(HttpExchange ex, long run) throws IOException, SQLException {
        long lastSeen = 0;
        String header = ex.getRequestHeaders().getFirst("Last-Event-ID");
        if (header != null && header.matches("\\d{1,9}")) lastSeen = Long.parseLong(header);

        var h = ex.getResponseHeaders();
        h.set("Content-Type", "text/event-stream");
        h.set("Cache-Control", "no-cache");
        ex.sendResponseHeaders(200, 0);

        try (OutputStream out = ex.getResponseBody(); var c = db();
             var query = c.prepareStatement("""
                     SELECT seq, type, data FROM run_events
                     WHERE run_id = ? AND seq > ? ORDER BY seq LIMIT 100""")) {
            long idleSince = System.nanoTime();
            while (true) {
                query.setLong(1, run);
                query.setLong(2, lastSeen);
                boolean done = false;
                boolean any = false;
                var sb = new StringBuilder();
                try (var rs = query.executeQuery()) {
                    while (rs.next()) {
                        lastSeen = rs.getLong(1);
                        String type = rs.getString(2);
                        sb.append("id: ").append(lastSeen).append("\nevent: ").append(type)
                          .append("\ndata: ").append(rs.getString(3)).append("\n\n");
                        any = true;
                        done = type.equals("done");
                    }
                }
                if (any) {
                    out.write(sb.toString().getBytes(StandardCharsets.UTF_8));
                    out.flush();                     // blocks if this reader is slow: nothing piles up here
                    idleSince = System.nanoTime();
                    if (done) return;
                    continue;                        // there may be more right away
                }
                if (System.nanoTime() - idleSince > 15_000_000_000L) {
                    out.write(": keepalive\n\n".getBytes(StandardCharsets.UTF_8));
                    out.flush();
                    idleSince = System.nanoTime();
                }
                Thread.sleep(100);                   // poll the log for new events
            }
        } catch (IOException e) {
            // the reader went away; the run is not affected
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    static void reply(HttpExchange ex, int status, String json) throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(status, body.length);
        try (var out = ex.getResponseBody()) {
            out.write(body);
        }
    }
}
```

The important parts:

- **`append`** is the heart of it. `UPDATE runs SET last_seq = last_seq + 1, status = ? WHERE id = ? AND status = ANY(...) RETURNING last_seq` checks the state, moves it, and returns the event's number in one statement. If it returns no row, the run is no longer in a state where this event is allowed, and nothing is written.
- **The worker** appends `started`, twenty `progress` events and `done`, each through `append`. When an `append` fails, the run was cancelled, and the worker stops.
- **Cancel** is just another `append`: a `done` event with status `cancelled`, allowed only from `queued` or `running`. Then it interrupts the worker's thread, which ends the `Thread.sleep` standing in for a step in progress. In a real system the step might be a running process or a remote call, and stopping it would mean killing the process or cancelling the call. A cancel that waits for a ten-minute step to finish isn't a cancel.
- **Cancel is idempotent.** Cancelling a finished run, or cancelling twice, returns `{"cancelled":false}` with status 200, not an error.
- **The stream** replays events after `Last-Event-ID` from the table, then polls for new ones every 100 ms. It sends at most 100 events per query and **blocks on `flush()`** if the client is slow. Nothing accumulates on the server: the events wait in the database, and each reader pulls at its own pace. That's requirement 7, for free.

```warn header="Each open stream holds a database connection"
To stay short, the stream keeps one JDBC connection open for as long as the client watches, and every request opens a new connection with `DriverManager`. A thousand viewers would mean a thousand PostgreSQL connections, far more than a database should hold ([Connection pools](https://balaji1202.github.io/java.info/connection-pool.html)). A real server borrows a pooled connection for each query and returns it between polls, or has one listener per instance that wakes all its streams (the second task).
```

Save the schema from above as `schema.sql`, create the tables in the `se-postgres` container, and start the server, with `PGPASSWORD` set as in [Setup](info:setup):

```bash
docker exec -i se-postgres psql -U postgres < schema.sql
java -cp postgresql-42.7.15.jar RunServer.java
```

Try it by hand:

```bash
curl -s -X POST localhost:8080/runs                     # {"run":1}
curl -sN localhost:8080/runs/1/events                   # watch it stream
curl -s -X POST localhost:8080/runs/1/cancel            # in another terminal
```

## The acceptance tests

`RunCheck.java` turns requirements 2, 4 and 5 into checks. It drops connections at random points and resumes, cancels a run in the middle of a step, and fires cancels at runs just as they finish:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;

// Acceptance checks for the run service: resume, cancel, and the complete-vs-cancel race.
public class RunCheck {
    static final HttpClient http = HttpClient.newHttpClient();
    static final String BASE = "http://localhost:" + System.getenv().getOrDefault("PORT", "8080") + "/runs";

    record Event(long id, String type, String data) {}

    public static void main(String[] args) throws Exception {
        var random = new Random(42);

        // 1. Resume: drop the connection after a random number of events, then reconnect.
        int perfect = 0;
        for (int trial = 0; trial < 20; trial++) {
            long run = start();
            int dropAfter = 1 + random.nextInt(21);
            var events = new ArrayList<Event>(read(run, 0, dropAfter));
            events.addAll(read(run, events.getLast().id(), Integer.MAX_VALUE));
            boolean ok = events.size() == 22 && events.getLast().type().equals("done");
            for (int i = 0; i < events.size(); i++) ok &= events.get(i).id() == i + 1;
            if (ok) perfect++;
        }
        System.out.println("resume: " + perfect + " of 20 runs complete, no gaps, no duplicates");

        // 2. Cancel in the middle of a step, and time it.
        long run = start();
        Thread.sleep(700);
        long t0 = System.nanoTime();
        String answer = post(BASE + "/" + run + "/cancel");
        long ms = (System.nanoTime() - t0) / 1_000_000;
        List<Event> all = read(run, 0, Integer.MAX_VALUE);
        Thread.sleep(1_000);                                     // would the worker write anything more?
        List<Event> later = read(run, 0, Integer.MAX_VALUE);
        System.out.printf("cancel: %s in %d ms, last event %s %s, events after cancel: %d%n",
                answer, ms, all.getLast().type(), all.getLast().data(), later.size() - all.size());

        // 3. Race: cancel right around the moment the run finishes.
        int cancelledCount = 0, succeededCount = 0, broken = 0;
        for (int trial = 0; trial < 20; trial++) {
            long r = start();
            Thread.sleep(3_400 + random.nextInt(400));          // a run takes about 3.6 s
            post(BASE + "/" + r + "/cancel");
            List<Event> events = read(r, 0, Integer.MAX_VALUE);
            long doneEvents = events.stream().filter(e -> e.type().equals("done")).count();
            if (doneEvents != 1) broken++;
            else if (events.getLast().data().contains("cancelled")) cancelledCount++;
            else succeededCount++;
        }
        System.out.printf("race: %d cancelled, %d succeeded, %d with more or fewer than one final event%n",
                cancelledCount, succeededCount, broken);
    }

    static long start() throws Exception {
        String body = post(BASE);
        return Long.parseLong(body.replaceAll("\\D", ""));
    }

    static String post(String url) throws Exception {
        var request = HttpRequest.newBuilder(URI.create(url)).POST(HttpRequest.BodyPublishers.noBody()).build();
        return http.send(request, HttpResponse.BodyHandlers.ofString()).body();
    }

    // Reads SSE events until "done" or until `limit` events have arrived.
    static List<Event> read(long run, long lastEventId, int limit) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create(BASE + "/" + run + "/events"));
        if (lastEventId > 0) builder.header("Last-Event-ID", Long.toString(lastEventId));
        var events = new ArrayList<Event>();
        try (var lines = http.send(builder.build(), HttpResponse.BodyHandlers.ofLines()).body()) {
            long id = 0;
            String type = null, data = null;
            for (var it = lines.iterator(); it.hasNext(); ) {
                String line = it.next();
                if (line.startsWith("id: ")) id = Long.parseLong(line.substring(4));
                else if (line.startsWith("event: ")) type = line.substring(7);
                else if (line.startsWith("data: ")) data = line.substring(6);
                else if (line.isEmpty() && type != null) {
                    events.add(new Event(id, type, data));
                    if (type.equals("done") || events.size() == limit) break;
                    type = null;
                }
            }
        }
        return events;
    }
}
```

A run against the server above. It takes about two and a half minutes; if you started the server with a different `PORT`, give `RunCheck` the same one:

```
resume: 20 of 20 runs complete, no gaps, no duplicates
cancel: {"cancelled":true} in 6 ms, last event done {"status":"cancelled"}, events after cancel: 0
race: 9 cancelled, 11 succeeded, 0 with more or fewer than one final event
```

- **Resume**: twenty random drop points, every event exactly once.
- **Cancel** took effect in 6 ms, the final event says `cancelled`, and a second later the worker had written nothing more, although it was in the middle of a step.
- **The race**: cancels landed around the moment runs finished, so some runs were cancelled and some succeeded first. What matters is the last column: no run ever got two final events, or none. That's the conditional update doing its job.

## When the server dies

Start a run, then kill the server one second in (`kill -9` on its process, or Ctrl+C in its terminal). Restart it and look at the database:

```bash
docker exec se-postgres psql -U postgres -c "SELECT id, status, last_seq FROM runs ORDER BY id DESC LIMIT 1"
```

```
 id | status  | last_seq
----+---------+----------
 42 | running |        6
```

Ask for the events after id 4:

```bash
curl -sN localhost:8080/runs/42/events -H "Last-Event-ID: 4"
```

```
id: 5
event: progress
data: {"step":4,"of":20}

id: 6
event: progress
data: {"step":5,"of":20}
```

The history survived the crash: that's what the durable log buys. But then the stream waits forever, because the run's worker died with the server, and nothing will ever append event 7. The run is an **orphan**, "running" with nobody running it.

Two things fix this in a real system, and both have their own articles:

- **Workers separate from the API, holding leases.** A worker claims a run with a lease that expires unless it's renewed. If the worker dies, the lease expires and another worker takes the run over. A [fencing token](info:process-pauses-fencing) stops the old worker from writing if it comes back. [Workers, leases and fencing tokens](info:workers-leases) builds this.
- **Resuming from a checkpoint without repeating side effects.** The new worker should continue from the last completed step, not from the start, and a step that charges a card or sends an email must not do it twice. See [Checkpoints](https://balaji1202.github.io/aiengineering.info/checkpoints.html) and [Idempotency](https://balaji1202.github.io/aiengineering.info/idempotency.html) for agents specifically.

At the very least, a **janitor** that marks orphans as failed keeps the system honest; that's the first task.

## What goes wrong

- **Cancel implemented as closing the stream.** The run keeps going, invisibly.
- **Two final states**, because "finish" and "cancel" each did a read-then-write instead of a conditional update.
- **Event numbers assigned in memory** by whichever server instance is streaming, so they disagree between instances and after restarts.
- **Events appended outside the transaction** that changed the state, so the log says "cancelled" while the table says "succeeded", or the other way round.
- **Orphaned runs** after a crash, "running" forever.
- **Resumed runs repeating side effects**, because the new worker started from step 1.

## Summary

- Treat a long-running job as a state machine with exactly one final state, and the stream as a reader of a durable, numbered event log.
- Change state with conditional updates (`WHERE status = ...`), and append the event in the same transaction, so concurrent finish and cancel can't both win.
- Resume with `Last-Event-ID` from the log; replay is exact because the database numbers the events.
- Cancel is an explicit, idempotent request that also stops the step in progress.
- Pull-based delivery from the log gives backpressure for free: slow readers wait on the socket, not in server memory.
- A durable log saves the history, not the work: workers need leases, checkpoints and idempotent steps to survive crashes.
- Write the guarantees as tests and attack them: random disconnects, cancels at the worst moment, killed processes.
