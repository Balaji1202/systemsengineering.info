# Load testing that tells the truth

Imagine a synthetic test for a web page that clicks a button, waits for the result, then clicks again. Real users don't behave like that: they arrive on their own schedule, whether or not your page is responding. If the page freezes for a second, the scripted clicker just waits politely, while real users pile up behind the freeze.

Load testing has the same trap, and it's one of the most consequential mistakes in performance work. Many load tools **slow down their own sending when the server slows down**, and so they under-report exactly the delays you care about. [Load test the service](info:load-test) used a load tool to find a bottleneck. This article is about whether to believe its percentiles.

## Two ways to generate load

- **Closed loop.** A fixed number of workers. Each sends a request, **waits for the reply**, then sends the next. When the server stalls, the workers stall too and send fewer requests. The request rate depends on the latency.
- **Open loop.** Requests arrive at a **fixed rate** (say 200 per second) no matter how the server is doing, like independent users. When the server stalls, requests pile up. Latency is measured from when each request **was supposed to be sent**.

Internet traffic is mostly open: one user's arrival doesn't wait for another's response. A closed loop correctly models a fixed set of clients that each wait for their reply, such as a batch job with 8 worker threads.

## The same server, two answers

Here's a server that answers in about 2 ms, except during the first second of every 5-second period, when nothing completes until that second is over. It stands in for a garbage-collection pause, a failover, or a lock held by a background job, like the stall in [Reading profiles](info:reading-profiles):

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.util.concurrent.Executors;

public class PauseServer {
    public static void main(String[] args) throws Exception {
        long start = System.currentTimeMillis();
        var server = HttpServer.create(new InetSocketAddress(8083), 1024);
        server.createContext("/", ex -> {
            long inPeriod = (System.currentTimeMillis() - start) % 5_000;
            long wait = inPeriod < 1_000 ? 1_000 - inPeriod : 2;      // stalled: wait it out
            try { Thread.sleep(wait); } catch (InterruptedException e) { }
            ex.sendResponseHeaders(200, -1);
            ex.close();
        });
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
    }
}
```

A small helper prints percentiles:

```java
import java.util.*;

class Stats {
    static void print(String name, Collection<Long> nanos) {
        long[] s = nanos.stream().mapToLong(Long::longValue).sorted().toArray();
        System.out.printf("%-11s %,6d requests | p50 %6.1f ms | p90 %6.1f ms | p99 %6.1f ms | p99.9 %6.1f ms | max %6.1f ms%n",
            name, s.length, at(s, 50), at(s, 90), at(s, 99), at(s, 99.9), s[s.length - 1] / 1e6);
    }

    static double at(long[] sorted, double p) {
        return sorted[(int) Math.ceil(p / 100 * sorted.length) - 1] / 1e6;
    }
}
```

The **closed-loop** client: 4 workers for 20 seconds, each timing its own request:

```java
import java.net.URI;
import java.net.http.*;
import java.util.*;
import java.util.concurrent.*;

public class ClosedLoop {
    public static void main(String[] args) throws Exception {
        var client = HttpClient.newHttpClient();
        var req = HttpRequest.newBuilder(URI.create("http://localhost:8083/")).build();
        var latencies = new ConcurrentLinkedQueue<Long>();
        long end = System.nanoTime() + 20_000_000_000L;
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int w = 0; w < 4; w++) {
                pool.submit(() -> {
                    while (System.nanoTime() < end) {
                        long t0 = System.nanoTime();
                        client.send(req, HttpResponse.BodyHandlers.discarding());
                        latencies.add(System.nanoTime() - t0);     // measured from the actual send
                    }
                    return null;
                });
            }
        }
        Stats.print("closed loop", latencies);
    }
}
```

The **open-loop** client: a request every 5 ms (200 per second) for 20 seconds, each on its own virtual thread so a slow reply never delays the next send. The key line is the last `latencies.add`: it measures from the **intended** send time, not from when the request actually went out:

```java
import java.net.URI;
import java.net.http.*;
import java.util.*;
import java.util.concurrent.*;

public class OpenLoop {
    public static void main(String[] args) throws Exception {
        var client = HttpClient.newHttpClient();
        var req = HttpRequest.newBuilder(URI.create("http://localhost:8083/")).build();
        var latencies = new ConcurrentLinkedQueue<Long>();
        long start = System.nanoTime(), intervalNanos = 5_000_000;
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < 4_000; i++) {
                long intended = start + i * intervalNanos;
                long sleep = intended - System.nanoTime();
                if (sleep > 0) Thread.sleep(sleep / 1_000_000, (int) (sleep % 1_000_000));
                pool.submit(() -> {
                    client.send(req, HttpResponse.BodyHandlers.discarding());
                    latencies.add(System.nanoTime() - intended);   // measured from the schedule
                    return null;
                });
            }
        }
        Stats.print("open loop", latencies);
    }
}
```

Put the four files in one folder. `Stats` isn't public, and since Java 22 the source launcher finds it in `Stats.java` next to the file you run. Start the server in one terminal (`java PauseServer.java`), then run `java ClosedLoop.java` and `java OpenLoop.java` in another. A typical run of each against the same server, on a laptop:

```
closed loop 20,448 requests | p50    3.2 ms | p90    3.4 ms | p99    3.9 ms | p99.9   14.5 ms | max 1007.8 ms
open loop    4,000 requests | p50    5.1 ms | p90  505.9 ms | p99  956.8 ms | p99.9 1002.3 ms | max 1007.6 ms
```

The same server has a p99 of **3.9 ms** by one test and **957 ms** by the other: 245 times apart. Both tools measured correctly what they measured. The difference is what they *didn't* measure.

![Closed loop against open loop during a stall](load-testing-coordinated-omission.svg)

In the closed loop, each of the 4 workers sent one request into each stall and then sat there for up to a second. Four stalls times four workers is about 16 slow requests out of 20,448, less than 0.1%, so they barely reach the p99.9. The requests those workers *would* have sent during the stall were never sent and never timed.

In the open loop, the stall lasts 1 second in every 5, and requests kept arriving at 200 per second. About **20% of all requests** arrived during a stall and waited for it to end, which is why the p90 is already half a second. That's what independent users would experience.

The term for the closed loop's blind spot is **coordinated omission**, from Gil Tene: the measuring client coordinates with the system it's measuring (it waits when the server stalls), and so omits the requests that would have seen the worst latency. The closed-loop report says "p99 is 4 ms, ship it". The open-loop report says "one request in five waits up to a second".

```warn header="Measure from the intended send time"
An open-loop tool must start the clock when a request *should* have been sent. A tool that sends on a schedule but times from the moment it actually managed to send (after its own threads were busy) reintroduces coordinated omission. wrk2, k6's arrival-rate executors, Gatling's open models, and vegeta are built for this. The classic `wrk` and `ab` are closed-loop tools.
```

## Rules for honest load tests

1. **Choose the model from the clients.** Open loop at a fixed or random arrival rate for services used by independent users. Closed loop only when the real clients are a fixed pool that waits.
2. **Measure latency from the intended send time.**
3. **Set the rate from a goal, then ramp.** Run steps (100, 200, 400, 800 requests per second…) and record percentiles and errors at each. Latency stays flat, then bends: that's the [knee](info:latency-throughput-queueing). [Capacity planning](info:capacity-planning) uses it.
4. **Run long enough to include rare events.** Garbage collections, cache refreshes, cron jobs, and checkpoints happen every few seconds or minutes. A 10-second test can miss them all. The stall above needs at least a minute of data to measure its tail well; hourly events need hours.
5. **Warm up, and test cold separately.** Discard the first 30 to 60 seconds for steady-state numbers (JIT compilation, connection pools, caches). Then measure a cold start and a failover on purpose.
6. **Use realistic traffic.** A mix of endpoints, realistic payload sizes and data volumes, realistic cache hit rates, and skew (a few hot keys). One URL with one query string measures one cache entry.
7. **Isolate the load generator.** A generator on the same machine competes for CPU, and a saturated generator becomes the bottleneck it's supposed to measure. Watch its CPU, and use more than one machine when needed. Test through the real path (load balancer, TLS) when you can.
8. **Watch the system, not only the client.** CPU, memory, pool waits, queue lengths, database load, garbage collection. A latency number without saturation data explains nothing.
9. **Count errors.** A fast `500` isn't a success. Report the error rate next to every latency.
10. **Repeat and record.** Run each step more than once and report the spread. Write down versions, instance types, configuration, data set, and commit, so someone can reproduce the result.

## Think time and connections

Real users pause between actions. A closed-loop test with think time models a number of concurrent **sessions**: each user produces `1 / (response time + think time)` requests per second. Decide whether your question is about **rate** ("can we handle 2,000 requests per second?") or about **concurrent connections** ("can we hold 50,000 WebSockets open?"). The first needs an open loop; the second needs many held connections, as in [WebSockets and backpressure](info:websockets-backpressure).

## Reading the results

- **Flat latency, then a sharp rise** as the rate grows: the knee. Note the rate there and the rate where errors start.
- **Throughput stops rising while latency rises**: a resource is saturated. Find it with the USE questions.
- **Throughput falls** as load rises: contention, or thrashing in a resource such as the database (as in [Connection pooling](info:connection-pooling)).
- **Periodic spikes**: something with a period. Match it to a timer, a garbage-collection cycle, or a scheduled job.

## Summary

- Closed-loop tools wait for each response before sending the next, so they send fewer requests during a stall and under-report the tail. This is coordinated omission.
- The same server measured p99 3.9 ms in a closed loop and 957 ms in an open loop; about 20% of open-loop requests arrived during a stall.
- For services with independent users, use an open-loop generator and measure latency from the intended send time.
- Ramp the rate in steps to find the knee, run long enough to include rare events, warm up, and test cold starts separately.
- Use realistic traffic and data, isolate the generator, watch the system's saturation signals, count errors, and repeat runs.
