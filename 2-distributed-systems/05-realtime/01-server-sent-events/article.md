# Server-sent events

Many pages stream updates from the server: a progress bar for an import, a live order status, a dashboard, or an AI model's answer appearing token by token. The browser opens an `EventSource` or reads a `fetch` body as a stream, appends what arrives, and it works beautifully on a developer's laptop.

Then it meets real life. A phone goes through a tunnel, a proxy buffers the response, a laptop sleeps, a server is redeployed. For anything that runs longer than a few seconds, the questions become: **what does the user see when the connection drops, and what happens to the work?**

Here we build a server-sent events endpoint with the JDK's HTTP server, drop the connection on purpose, and make the client resume without losing or repeating a single event. [WebSockets and server-sent events](https://balaji1202.github.io/java.info/websockets-sse.html) shows the Spring way to send events; here we look at the protocol and the design that makes streams survive disconnects.

## The protocol

**Server-sent events** (SSE) are a very small protocol. The server answers an ordinary HTTP `GET` with `Content-Type: text/event-stream`, keeps the response open, and writes events as plain text:

```
id: 24
event: progress
data: {"step":24,"of":59}

```

Each event is a few `field: value` lines followed by a **blank line**. The fields:

- `data`: the payload. Several `data` lines in one event are joined with newlines.
- `event`: a name, so the client can listen for different kinds of event.
- `id`: the event's id. The client remembers the last one it saw.
- `retry`: how many milliseconds the client should wait before reconnecting.

A line that starts with `:` is a comment, ignored by clients. It's useful as a heartbeat.

In the browser, `EventSource` parses the stream:

```js
const source = new EventSource("/runs/r1/events");
source.addEventListener("progress", e => {
  const { step, of } = JSON.parse(e.data);
  progressBar.value = step / of;
});
source.addEventListener("done", () => source.close());
```

What makes SSE more than "a response that doesn't end" is what `EventSource` does when the connection drops: it **reconnects automatically**, and sends a `Last-Event-ID` header with the id of the last event it received. A server that keeps its events can use that header to **resume** exactly where the client left off.

SSE is one-way, server to client. It runs over plain HTTP/1.1 or HTTP/2, so proxies, load balancers and authentication cookies work as for any request. When the client also needs to send a lot, look at [WebSockets](info:websockets-backpressure).

## The run is not the connection

The most important decision comes before any code. Suppose a user starts a long job: an import, a report, or an AI agent that calls tools for two minutes. If the job runs **inside** the HTTP request that streams its progress, a dropped connection kills the job, or leaves it running with nobody able to see it.

The better design separates the two:

![The work writes to an event log; streams only read it](server-sent-events-run-log.svg)

- `POST /runs` starts the work in the background and returns its id at once.
- The work appends **events** to a log, numbered 1, 2, 3 and so on, in order.
- `GET /runs/{id}/events` is only a **reader** of that log. It sends what the client hasn't seen, then follows new events as they're appended.

Now a client can disconnect and reconnect at any time, several clients can watch the same run, and the work neither knows nor cares. Streaming an LLM's answer fits the same shape: the model's tokens are the events. [Streaming](https://balaji1202.github.io/aiengineering.info/streaming.html) covers the model side; this article is about the delivery.

## A server

Save `SseServer.java`. To keep it short, the log lives in memory; in [Resumable streams](info:resumable-streams) it moves to PostgreSQL so it survives restarts.

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicLong;

public class SseServer {
    record Event(long id, String type, String data) {}

    // Everything one run has emitted, in order. Readers wait here for new events.
    static final class RunLog {
        private final List<Event> events = new ArrayList<>();

        synchronized void append(String type, String data) {
            events.add(new Event(events.size() + 1, type, data));   // ids 1, 2, 3, ... assigned by the log
            notifyAll();
        }

        // Events with id > afterId; waits up to timeoutMs if there are none yet.
        synchronized List<Event> after(long afterId, long timeoutMs) throws InterruptedException {
            if (events.size() <= afterId) wait(timeoutMs);
            return List.copyOf(events.subList((int) Math.min(afterId, events.size()), events.size()));
        }
    }

    static final Map<String, RunLog> runs = new ConcurrentHashMap<>();
    static final AtomicLong nextRun = new AtomicLong(1);

    public static void main(String[] args) throws Exception {
        int port = Integer.parseInt(System.getenv().getOrDefault("PORT", "8080"));
        var server = HttpServer.create(new InetSocketAddress(port), 100);
        server.createContext("/runs", SseServer::route);
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println("listening on " + port);
    }

    static void route(HttpExchange exchange) throws IOException {
        String[] path = exchange.getRequestURI().getPath().split("/");   // "", "runs", id, "events"
        if (exchange.getRequestMethod().equals("POST") && path.length == 2) {
            startRun(exchange);
        } else if (exchange.getRequestMethod().equals("GET") && path.length == 4 && path[3].equals("events")) {
            streamEvents(exchange, path[2]);
        } else {
            exchange.sendResponseHeaders(404, -1);
            exchange.close();
        }
    }

    // POST /runs: start the work in the background and return its id at once.
    static void startRun(HttpExchange exchange) throws IOException {
        String id = "r" + nextRun.getAndIncrement();
        var log = new RunLog();
        runs.put(id, log);
        Thread.startVirtualThread(() -> {
            try {
                for (int step = 1; step <= 59; step++) {
                    Thread.sleep(50);                                 // pretend to work
                    log.append("progress", "{\"step\":" + step + ",\"of\":59}");
                }
                log.append("done", "{\"status\":\"succeeded\"}");
            } catch (InterruptedException e) {
                log.append("done", "{\"status\":\"failed\"}");
            }
        });
        byte[] body = ("{\"run\":\"" + id + "\"}").getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json");
        exchange.sendResponseHeaders(201, body.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(body);
        }
    }

    // GET /runs/{id}/events: replay what the client missed, then follow new events live.
    static void streamEvents(HttpExchange exchange, String id) throws IOException {
        RunLog log = runs.get(id);
        if (log == null) {
            exchange.sendResponseHeaders(404, -1);
            exchange.close();
            return;
        }
        long lastSeen = parseId(exchange.getRequestHeaders().getFirst("Last-Event-ID"));

        var headers = exchange.getResponseHeaders();
        headers.set("Content-Type", "text/event-stream");
        headers.set("Cache-Control", "no-cache");
        headers.set("X-Accel-Buffering", "no");                     // ask nginx-style proxies not to buffer
        exchange.sendResponseHeaders(200, 0);                       // 0 = length unknown: stream the body

        try (OutputStream out = exchange.getResponseBody()) {
            while (true) {
                List<Event> batch = log.after(lastSeen, 15_000);
                if (batch.isEmpty()) {
                    out.write(": keepalive\n\n".getBytes(StandardCharsets.UTF_8));   // a comment line
                    out.flush();
                    continue;
                }
                for (Event e : batch) {
                    String frame = "id: " + e.id() + "\nevent: " + e.type() + "\ndata: " + e.data() + "\n\n";
                    out.write(frame.getBytes(StandardCharsets.UTF_8));
                    lastSeen = e.id();
                }
                out.flush();
                if (batch.getLast().type().equals("done")) return;   // the run is over: end the stream
            }
        } catch (IOException e) {
            // the client disconnected; the run carries on without it
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    static long parseId(String header) {
        try {
            return header == null ? 0 : Long.parseLong(header.trim());
        } catch (NumberFormatException e) {
            return 0;
        }
    }
}
```

The parts that matter:

- **The log assigns the ids**, not the connection. Event 24 is event 24 for every client, on every reconnect.
- **`sendResponseHeaders(200, 0)`**: a length of 0 tells the JDK server the length is unknown, so it streams the body with chunked encoding and we can keep writing.
- **The one rule of resuming**: send only events with an id greater than `Last-Event-ID`.
- **`flush()` after every batch**, or events sit in a buffer.
- **A heartbeat**: after 15 quiet seconds, the server writes a comment line. Proxies and load balancers close connections that look idle, and a write is also how the server notices that a client has gone (the write fails).
- **A final `done` event** ends the stream. `EventSource` reconnects whenever a connection closes, even after a normal end, so the client needs a way to know there's nothing more to wait for.

Run it and watch the raw stream with `curl` (`-N` turns off curl's own buffering):

```bash
java SseServer.java &
curl -s -X POST localhost:8080/runs
```

```
{"run":"r1"}
```

```bash
curl -sN -i localhost:8080/runs/r1/events -H "Last-Event-ID: 57"
```

```
HTTP/1.1 200 OK
X-accel-buffering: no
Date: Wed, 30 Dec 2026 04:22:22 GMT
Transfer-encoding: chunked
Content-type: text/event-stream
Cache-control: no-cache

id: 58
event: progress
data: {"step":58,"of":59}

id: 59
event: progress
data: {"step":59,"of":59}

id: 60
event: done
data: {"status":"succeeded"}
```

We asked to resume after event 57, so the server sent 58, 59 and 60, and ended the stream.

## Drop the connection, then resume

Now a client that behaves like `EventSource`, written with `HttpClient`, so we can drop the connection on purpose. It starts a run, reads `dropAfter` events, closes the connection, and reconnects either with `Last-Event-ID` or, for comparison, without it. Then it checks for gaps and duplicates. Save `SseClient.java`:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeSet;

public class SseClient {
    static final HttpClient client = HttpClient.newHttpClient();
    static final String BASE = "http://localhost:" + System.getenv().getOrDefault("PORT", "8080");

    public static void main(String[] args) throws Exception {
        int dropAfter = Integer.parseInt(args[0]);
        boolean resume = args.length < 2 || !args[1].equals("no-resume");

        var start = HttpRequest.newBuilder(URI.create(BASE + "/runs"))
                .POST(HttpRequest.BodyPublishers.noBody()).build();
        String body = client.send(start, HttpResponse.BodyHandlers.ofString()).body();
        String run = body.replaceAll(".*\"run\":\"([^\"]+)\".*", "$1");

        var received = new ArrayList<Long>();
        long last = read(run, 0, dropAfter, received);              // first connection, dropped early
        System.out.println("connection dropped after event " + last);
        read(run, resume ? last : 0, Integer.MAX_VALUE, received);  // reconnect

        var distinct = new TreeSet<>(received);
        var gaps = new ArrayList<Long>();
        for (long id = 1; id <= distinct.last(); id++) if (!distinct.contains(id)) gaps.add(id);
        System.out.printf("received %d events, %d distinct, gaps %s, duplicates %d%n",
                received.size(), distinct.size(), gaps, received.size() - distinct.size());
    }

    // Reads events until "done" or until `limit` events arrived; returns the last id seen.
    static long read(String run, long lastEventId, int limit, List<Long> received) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create(BASE + "/runs/" + run + "/events"));
        if (lastEventId > 0) builder.header("Last-Event-ID", Long.toString(lastEventId));
        var response = client.send(builder.build(), HttpResponse.BodyHandlers.ofLines());

        long lastId = lastEventId;
        int count = 0;
        try (var lines = response.body()) {                         // closing the stream drops the connection
            var it = lines.iterator();
            String event = null;
            while (it.hasNext()) {
                String line = it.next();
                if (line.startsWith("id: ")) lastId = Long.parseLong(line.substring(4));
                else if (line.startsWith("event: ")) event = line.substring(7);
                else if (line.isEmpty() && event != null) {         // a blank line ends one event
                    received.add(lastId);
                    count++;
                    if ("done".equals(event) || count == limit) break;
                    event = null;
                }
            }
        }
        return lastId;
    }
}
```

Drop the connection after 23 events and resume:

```bash
java SseClient.java 23
```

```
connection dropped after event 23
received 60 events, 60 distinct, gaps [], duplicates 0
```

Every event exactly once, across the interruption. While the client was away, the run kept going and its events piled up in the log; on reconnect the server replayed 24 to 59 and then the `done` event.

Now the same drop, reconnecting the naive way, without `Last-Event-ID`:

```bash
java SseClient.java 23 no-resume
```

```
connection dropped after event 23
received 83 events, 60 distinct, gaps [], duplicates 23
```

The server started from the beginning and the client saw events 1 to 23 twice. Duplicates are the mild failure. A server that only pushes live events and stores nothing does worse: everything emitted while the client was away is simply **lost**. Resume works only because events are **stored and numbered**.

## Details that bite in production

**Proxies buffer.** Many reverse proxies and CDNs collect a whole response before passing it on, so the user sees nothing until the run finishes. `Cache-Control: no-cache` and nginx's `X-Accel-Buffering: no` turn that off; other proxies have their own settings. Test through the real path, not only against `localhost`.

**Browsers limit connections.** Over HTTP/1.1 a browser opens about six connections per host ([HTTP versions, keep-alive and connection pools](info:http-versions)), and each open `EventSource` holds one. A few tabs with a few streams each can starve the page's other requests. Over HTTP/2, streams share one connection and the limit is much higher.

**Authentication.** `EventSource` can't set an `Authorization` header. Use a cookie, or stream with `fetch` (which can send headers) and handle reconnection yourself. Don't put a long-lived token in the URL: URLs end up in logs.

**Reconnect storms.** When a server restarts, every client it served reconnects at the same moment. `EventSource` waits the `retry` interval (a few seconds by default) before reconnecting. A `fetch`-based client should back off exponentially, with random jitter, so thousands of clients spread out instead of arriving together.

**Retention.** Keep events at least as long as a client might reasonably come back (minutes to days, depending on the product), then delete them or compact them into a summary.

**Many server instances.** Behind a load balancer, a reconnect may reach a different instance. Every instance must read the **same** log, so that event 24 means the same thing everywhere. An in-memory log, like ours, works only with one instance.

## What the client should do

- Keep the last event id, and reconnect with it.
- Apply events **idempotently**: receiving event 24 twice must not break the display. Ignore any id you've already applied.
- Show **connection state** ("reconnecting...") separately from **run state** ("running"), so a dropped connection doesn't look like a failed job.
- To cancel, call an endpoint such as `POST /runs/{id}/cancel`. Closing the stream only stops *watching*; the run carries on. [Resumable streams](info:resumable-streams) adds cancellation.
- Stop reconnecting when the `done` event arrives.

## Summary

- SSE is an HTTP response with `Content-Type: text/event-stream` that the server keeps writing `id`, `event` and `data` lines to, one blank line per event.
- `EventSource` reconnects on its own and sends `Last-Event-ID`; the server resumes by sending only events with a greater id.
- Keep the work independent of the connection: the work appends to a numbered event log, and streams only read it.
- Without stored, numbered events, a reconnect means duplicates at best and lost events at worst.
- Send heartbeats, end with a final event, disable proxy buffering, and plan for connection limits, authentication and reconnect storms.
