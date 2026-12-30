# Reading profiles without fooling yourself

An endpoint takes 800 ms. A CPU profile of the service shows nothing interesting, because the time went to waiting for another service, and a profile only sees work, not waiting. Each kind of performance data answers a different question, and using the wrong one leads nowhere.

A **profile** answers "where is the CPU going?" A **trace** answers "where is the *time* going, across services?" **Metrics** answer "when did it change, and for whom?" This article shows how to choose the view, how to read a JVM profile at a basic level, and the traps that make good engineers draw wrong conclusions.

## What a profiler records

A **sampling profiler** interrupts the program at regular intervals, about every 10 to 20 ms, and records the stack of each thread that's running on a CPU at that moment. Functions that use a lot of CPU appear in many samples. Count the samples per method and you get a picture of where the CPU time goes, at a small cost to the program.

The JDK ships one: **JDK Flight Recorder (JFR)**. It's built into every JVM since JDK 11 and needs no agent and no code change. Start a recording when you launch the program:

```bash
java -XX:StartFlightRecording=duration=30s,filename=rec.jfr,settings=profile -cp out MyServer
```

or attach to one that's already running (`jcmd` lists Java processes and their ids):

```bash
jcmd <pid> JFR.start duration=30s filename=rec.jfr settings=profile
```

Run your load while it records, then read the result with the `jfr` tool from the JDK:

```bash
jfr view hot-methods rec.jfr
```

`settings=profile` samples more often and records more events than the cheaper `settings=default`. Use `profile` for a short capture in a test, `default` when you leave a recording on in production. [Profiling with JFR](info:profiling-jfr) is an optional deep dive that goes further: aggregating samples by line, allocation profiles, sampling error, and the recorder's own overhead.

```warn header="A CPU profile doesn't show waiting"
A thread that's blocked, waiting for a lock, a database reply, or a socket, isn't on a CPU, so CPU samples never catch it. A profile can be 99% "your code" while users wait mostly for something else. That's the single most important fact about reading profiles.
```

JFR does record waiting, but as separate events: a thread that waits for a monitor, parks, sleeps, or blocks on a socket read for longer than a threshold produces an event with the duration and the stack. Views such as `contention-by-site` and `socket-reads-by-host` read them. The example below uses both kinds of view.

## A decision tree for "it's slow"

When someone says "the API is slow", walk down these questions in order. Each one tells you which view to open next.

![Decision tree for a slow service](reading-profiles-decision-tree.svg)

1. **Slow for everyone, or for some?** Break latency down by endpoint, customer, region, and request size. A problem for one tenant with a huge account looks like a general slowdown in an average.
2. **Slow inside my process, or before it?** Compare the duration your server records with the duration the client sees. If they differ, the time goes to the network, the load balancer, or a queue *before* your handler runs.
3. **Is the CPU saturated?** If utilization is near 100% and runnable threads are queuing, take a CPU profile.
4. **CPU low but latency high? Then it's waiting.** Use a distributed trace (which span is long: the database, another service?), JFR's lock and I/O events, and pool wait metrics. A thread dump (`jcmd <pid> Thread.print`) taken during the slowness shows what every thread is waiting for right now.
5. **Memory pressure?** Look at heap use after each collection, how often the garbage collector runs, and how much CPU it uses.
6. **Did something change?** Deploys, configuration, traffic mix, data size, and dependencies. Overlay them on the latency graph.

## Profile patterns and what they usually mean

| You see | Likely cause |
|---|---|
| One method of yours with a huge share | An expensive call in a hot loop, or an algorithm problem. For example, `String.format` inside a sort comparator runs `n log n` times per request. |
| `java.util.regex`, `String.format`, `toLowerCase` in a loop | The same work recomputed per request or per item. Compute it once. |
| Many young collections, high allocation pressure | Lots of short-lived garbage per request. See [Memory and allocation](info:allocation) (deep dive). |
| Entries in `jfr view contention-by-site` | Threads queue for a lock. See [Concurrency and contention](info:contention) (deep dive). |
| Few samples, low CPU, high latency | Waiting: database, downstream calls, pools, locks. Use traces and wait events, not the CPU profile. |
| Jackson or other serialization near the top | Payload cost. Send fewer bytes ([Payload costs](info:payload-costs)). |
| A flat profile: hundreds of small entries | No single hot spot. Gains now come from architecture (fewer round trips, caching, less work per request), not from tuning one function. |

## Example: a healthy profile and a sick service

This server does about a millisecond of CPU work per request, then reads a shared price table under a lock. Every 3 seconds a background "refresh" job holds that lock for 500 ms:

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.util.concurrent.Executors;

public class StallServer {
    static final Object TABLE_LOCK = new Object();
    static long[] prices = new long[1_000];

    public static void main(String[] args) throws Exception {
        Thread.ofPlatform().daemon().start(() -> {
            while (true) {
                sleep(3_000);
                synchronized (TABLE_LOCK) {      // the refresh holds the lock...
                    sleep(500);                  // ...while it "reloads" for 500 ms
                }
            }
        });
        var server = HttpServer.create(new InetSocketAddress(8082), 128);
        server.createContext("/price", ex -> {
            long total = work();
            synchronized (TABLE_LOCK) { total += prices[(int) (total & 1023)]; }
            byte[] body = Long.toString(total).getBytes();
            ex.sendResponseHeaders(200, body.length);
            try (var out = ex.getResponseBody()) { out.write(body); }
        });
        server.setExecutor(Executors.newFixedThreadPool(8));
        server.start();
    }

    static long work() {                         // about a millisecond of CPU
        long x = 0;
        for (int i = 0; i < 300_000; i++) x += Long.numberOfTrailingZeros(x * 31 + i);
        return x;
    }

    static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { throw new RuntimeException(e); }
    }
}
```

We start it with a 30-second recording and put load on it for 18 seconds with 8 clients. The load generator is `LoadGen` from [Profiling with JFR](info:profiling-jfr#the-service-under-test): a closed-loop client that prints percentiles. Copy it from there even if you skip the rest of that deep dive; any HTTP load tool works too:

```bash
javac -d out StallServer.java LoadGen.java
java -XX:StartFlightRecording=duration=30s,filename=stall.jfr,settings=profile -cp out StallServer &
java -cp out LoadGen http://localhost:8082/price 8 0 18
```

Wait until the 30 seconds are up, so the recording is written, before you read it.

The CPU view, on a 10-core laptop:

```
$ jfr view hot-methods stall.jfr

Method                                                    Samples Percent
--------------------------------------------------------- ------- -------
StallServer.work()                                          6,440  99.03%
sun.net.httpserver.Utils.checkHeader(String, boolean)           5   0.08%
java.util.Arrays.copyOf(byte[], int)                            3   0.05%
```

That profile is "healthy": nearly all CPU goes to the work the service exists to do. If you only looked here, you'd conclude the code is fine and maybe try to make `work()` faster.

The wait view tells another story:

```
$ jfr view contention-by-site stall.jfr

StackTrace                                   Count   Avg.   Max.
-------------------------------------------- ----- ------ ------
StallServer.lambda$main$1(HttpExchange)         40 510 ms 510 ms
```

Forty times, a request thread waited about half a second to enter the `synchronized` block in the handler. And the latency the clients measured, in a second run without the recorder:

```
requests 94027 | 6268 req/s | p50 1.0 ms | p99 3.6 ms | p99.9 27.3 ms | max 581.2 ms | over 100 ms 36
```

The p50 and p99 look excellent; the maximum is over half a second. Periodic stalls barely move averages or CPU profiles. They show up as spikes in a latency time series, in the maximum, and in wait events. (This p99 is also far too optimistic, for a reason that has nothing to do with the server: the load generator stops sending while it waits. [Load testing](info:load-testing) shows that the honest p99 for this kind of stall is hundreds of milliseconds.)

The fix isn't in `work()`. It's to stop the refresh from holding the lock while it loads: build the new table outside the lock, then swap a reference. Task 1 does that.

## Traps when you interpret data

- **Confirmation bias.** You decide the cause, then read the profile until it agrees. Write your hypothesis down *before* you measure, so you notice when the evidence disagrees.
- **Optimizing the wrong layer.** Shaving 5 ms of CPU from a handler that waits 300 ms for a query.
- **Microbenchmark illusions.** A function that gets 17 times faster in isolation may make the service only a few times faster, because the benchmark leaves out HTTP, serialization, and the network. Always confirm at the service level.
- **Noise.** Two identical runs of a load test on a shared machine can differ by 10 to 20%. Repeat runs and compare the spread before you call a 5% change an improvement.
- **Warm-up.** A fresh JVM runs interpreted code first and compiles hot methods while running. The first seconds are slow for reasons that disappear later. Discard warm-up for steady-state numbers, and measure cold starts separately if they matter.
- **Toy data.** An `O(n²)` loop is fast at `n = 100`. Test with production-sized data.
- **Two changes at once.** If both a fix and a library upgrade went in, you don't know which one helped.
- **One run, or averages only.** Report the spread and the tail.

## Writing the finding

A performance finding someone else can trust has six parts: the **symptom** with numbers, the **method** (load, duration, tools, machine), the **evidence** (profile excerpt, trace, wait events), the **cause**, the **fix**, and **before and after** numbers with caveats.

"Optimized the price endpoint" isn't a finding. This is:

> The `/price` endpoint had a maximum latency of 581 ms against a p50 of 1 ms (8 closed-loop clients, 15 s, laptop). JFR showed 40 waits of 510 ms on the table lock in the handler, caused by the refresh job holding it during its 500 ms reload. After building the new table outside the lock and swapping a `volatile` reference, the maximum fell to 11.5 ms and no request took over 100 ms (same load). The CPU profile was unchanged, as expected.

## Summary

- Choose the view by the question: profiles for CPU, traces and wait events for waiting, metrics for when and for whom.
- JFR is built into the JDK: record with `-XX:StartFlightRecording` or `jcmd <pid> JFR.start`, read with `jfr view hot-methods`.
- A CPU profile shows only threads that are running. Low CPU with high latency means waiting; look at `contention-by-site`, socket events, thread dumps, and traces.
- Walk the decision tree: who is slow, where (in the process or before it), CPU or waiting, memory, and what changed.
- Periodic stalls hide in averages and CPU profiles and show up in maxima, time series, and wait events.
- Write the hypothesis before measuring, change one thing, repeat runs, and report findings with setup, evidence, and before and after numbers.
