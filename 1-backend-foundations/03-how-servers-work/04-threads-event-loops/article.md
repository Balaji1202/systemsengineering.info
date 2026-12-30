# Threads and event loops

A server handles a thousand requests at once. One of them generates a large PDF, synchronously, for three seconds. Whether the other 999 notice depends on how the server does many things at once: if they all share the thread that's busy with the PDF, every user waits. The rule that follows is short: **don't block the thread that serves everyone**. This article compares the three ways a server can do many things at once. Then you freeze a Java server on purpose and fix it, twice.

## Three ways to do many things at once

A server has to deal with many clients at the same time. There are three basic models.

**Processes.** Each has its own private memory, as we saw in [Processes, file descriptors and system calls](info:processes-syscalls). They can't corrupt each other, and if one crashes the others carry on. The cost is weight: a process is slow to start and uses a lot of memory. Chrome isolates tabs this way; nginx and PostgreSQL run a process per worker or per connection.

**Threads.** Threads live inside one process and **share its memory**. They're lighter than processes and can work on the same data without copying it. Shared memory brings **data races**: two threads change the same value at the same time and the result depends on timing. [Synchronization](https://balaji1202.github.io/java.info/synchronization.html) covers how Java prevents them. An operating-system thread also reserves its own stack (by default 1 MB of address space on 64-bit Linux for a Java thread), and the kernel spends CPU time switching between threads.

**Event loops.** One thread watches many connections at once and runs a small piece of code, a callback, whenever one of them is ready. It never waits on any single connection. This is the browser's model and Node's. Idle connections cost almost nothing, and there are no data races on your variables because one thread runs everything. The price is one strict rule: **never block that thread**.

![Thread per connection and event loop](threads-event-loops-models.svg)

| Model | Memory per client | Isolation | Good for | Breaks when |
|---|---|---|---|---|
| Processes | high | strong | untrusted or crash-prone work | you need to share lots of data |
| Threads | medium | none: shared memory | blocking code, CPU work on shared data | races, deadlocks, too many threads |
| Event loop | very low | none | many mostly idle connections | anything blocks the loop |

## How an event loop works

Node.js, the JavaScript server runtime, is the best-known event loop: it runs your code on one thread. When your code asks for something slow, such as reading from a socket, Node doesn't wait. It asks the kernel to say when the socket is ready, registers a callback, and goes back to the loop. When data arrives, the callback runs as soon as the thread is free. The kernel mechanism behind "tell me which sockets are ready" is `epoll` on Linux; the `eventpoll` file descriptor you saw inside `jwebserver` was one. [The C10k problem](info:c10k) looks at it closely.

The most common misunderstanding: **asynchronous code doesn't move CPU work anywhere.** A callback, a `CompletableFuture` stage, or JavaScript's `async`/`await` lets the thread do other things while it *waits for I/O*. A callback that computes for 3 seconds blocks the loop's thread for 3 seconds, however it's written. Things that quietly block an event loop:

- parsing or serializing a very large JSON document,
- blocking calls in a request path: reading a file, a JDBC query, a `Thread.sleep`,
- a regular expression with catastrophic backtracking (an attack called ReDoS),
- password hashing, large sorts, big loops,
- server-side rendering of a big page, which is CPU work even though it looks like "just rendering".

Java servers use event loops too. Netty, the engine under Spring WebFlux and many other frameworks, runs a few event-loop threads. And the JDK's own `HttpServer`, which we've been using, has one thread, its **dispatcher**, that accepts connections and reads requests. Unless you give it an executor, it also runs your handlers on that same thread. It is a small event loop, and we can block it.

## Freeze a server

Save `BlockServer.java`. It has a `/report` endpoint that burns the CPU for 3 seconds, standing in for building a large report, and a `/health` endpoint that does nothing:

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.util.concurrent.Executors;

public class BlockServer {
    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress(3000), 100);
        server.createContext("/report", exchange -> {      // CPU-heavy: builds a big report
            burn(3000);
            reply(exchange, "report done\n");
        });
        server.createContext("/health", exchange -> reply(exchange, "ok\n"));
        if (args.length > 0 && args[0].equals("virtual")) {
            server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        }                                                   // otherwise: one thread runs every handler
        server.start();
        System.out.println("listening on 3000" + (args.length > 0 ? " (" + args[0] + ")" : " (single thread)"));
    }

    static void burn(long ms) {                             // stands in for real CPU work
        long end = System.nanoTime() + ms * 1_000_000;
        while (System.nanoTime() < end) { }
    }

    static void reply(HttpExchange exchange, String text) throws IOException {
        byte[] body = text.getBytes();
        exchange.sendResponseHeaders(200, body.length);
        try (var out = exchange.getResponseBody()) {
            out.write(body);
        }
    }
}
```

Start it with no argument, so every handler runs on the dispatcher thread:

```bash
java BlockServer.java &
```

Start a report in the background, then time a health check right after it:

```bash
curl -s localhost:3000/report &
sleep 0.3; time curl -s localhost:3000/health
```

Predict first: `/health` does no work at all, so a few milliseconds. In a measured run:

```
ok

real	0m2.742s
```

`/health` wasn't slow. It was stuck behind the report, waiting for the only thread. Every user of this server would have felt a 3-second freeze, and a load balancer checking `/health` might have decided the server was dead.

## Give each request its own thread

Restart the server with a virtual thread per request:

```bash
java BlockServer.java virtual &
curl -s localhost:3000/report &
sleep 0.3; time curl -s localhost:3000/health
```

```
ok

real	0m0.038s
```

The dispatcher now only reads the request and hands it to a new thread, so it's free for the next one. The report still takes 3 seconds for the one user who asked for it, and nobody else waits.

Java's [virtual threads](https://balaji1202.github.io/java.info/virtual-threads.html) make this thread-per-request style cheap. They're managed by the JVM rather than the kernel and start with a tiny stack. When a virtual thread blocks on I/O, the JVM parks it and uses the underlying OS thread, its **carrier**, for another virtual thread. You write plain blocking code and get most of an event loop's efficiency. Go's goroutines work the same way.

## A trap: virtual threads don't make CPU work free

Virtual threads help when threads *wait*. They don't help when threads *compute*. The JVM runs virtual threads on a small pool of carriers, by default one per CPU core, and a virtual thread that computes keeps its carrier busy until it blocks or finishes.

Find out how many cores the lab container has with `nproc` (10 here; yours may differ). Send that many reports at once, then a health check:

```bash
for i in $(seq $(nproc)); do curl -s -o /dev/null localhost:3000/report & done
sleep 0.5; time curl -s localhost:3000/health
```

```
ok

real	0m2.504s
```

The health check waited again. Ten CPU-bound reports occupied all ten carriers, and `/health`'s virtual thread had nowhere to run until one finished. With platform threads the kernel would have taken turns between them, time-slicing every few milliseconds; the virtual-thread scheduler doesn't take a running thread off its carrier.

The fix is to give CPU-heavy work its own bounded pool of platform threads, so it can't take every carrier. That's the first task below.

```smart header="Event loop lag and pool saturation"
You don't have to guess whether a loop is blocked. Node measures **event loop lag**, how late its timers run: near zero when healthy, seconds when something blocks. In Java, watch the equivalent for your pools: how many tasks are queued and how long they wait. `jcmd PID Thread.print` shows what every platform thread is doing right now; a dump that shows every worker inside the same CPU-heavy method is the Java version of a blocked event loop.
```

## Which model when

- **Many mostly idle connections** (chat, streaming, APIs that wait on databases): an event loop, or virtual threads, which give you the same economy with simpler code.
- **Blocking libraries everywhere** (JDBC, most SDKs): threads. With virtual threads, the thread count stops being the limit.
- **CPU-heavy work** (reports, image processing, password hashing): a bounded pool sized to the cores, separate from the threads that serve requests.
- **Untrusted or crash-prone work** (running code you didn't write): separate processes, or containers.

Most real Java services mix them: a framework accepts connections with a few event-loop or dispatcher threads, runs request handlers on virtual or pooled threads, and sends CPU-heavy work to a separate pool. [Executors](https://balaji1202.github.io/java.info/executors.html) shows the pools.

## Summary

- Processes isolate, threads share memory, event loops serve many connections on one thread. Each has a failure mode: weight, races, and blocking.
- Asynchronous code frees a thread while it waits for I/O; it does nothing for CPU work.
- The JDK `HttpServer` without an executor runs every handler on its single dispatcher thread: one slow handler stalls every request.
- Virtual threads make thread-per-request cheap for I/O-bound work.
- CPU-bound work on virtual threads can occupy every carrier; give it a separate, bounded pool of platform threads.
- Measure instead of guessing: event loop lag in Node, pool queue length and thread dumps in Java.
