# Latency, throughput and queueing

When an endpoint is slow, rewriting code at random rarely helps. The discipline is: measure, find the bottleneck, change one thing, and measure again, with profilers and load generators as the tools. It comes with two warnings. Your intuition about the bottleneck is usually wrong, and an optimization you didn't measure is a change you can't defend.

This chapter teaches that discipline for services. This first article gives you the vocabulary and one idea that explains most of what you'll see: **queues**. A server at 90% utilization isn't "10% away from full". It's on the steep part of a curve where a small increase in load multiplies latency.

## The method

Every investigation in this chapter follows the same loop:

1. **Write the goal as a number.** "p99 of `GET /search` under 200 ms at 500 requests per second", not "make search faster".
2. **Measure a baseline** under a realistic, repeatable load.
3. **Find the bottleneck with evidence**: a profile, a trace, a queue length. Not a hunch.
4. **Form one hypothesis and change one thing.**
5. **Measure again** and compare with the baseline, including how much the numbers vary between identical runs.
6. **Stop when the goal is met.** More optimization costs code complexity and rarely pays.

Two checklists help with step 3. For every **resource** on the request path (CPU, memory, disk, network, connection pools, locks, thread pools), Brendan Gregg's **USE** method asks about its **U**tilization (how busy it is), **S**aturation (whether work is queuing for it), and **E**rrors. For every **service**, the **RED** view from [Observability with RED metrics](info:observability-red) gives **R**ate, **E**rrors, and **D**uration. Between them they find most problems: a resource with a queue in front of it is usually the bottleneck.

## Four quantities

- **Latency**: how long one request takes. Reported as **percentiles** (p50, p95, p99), never only as an average. [Scalability and percentiles](info:scalability-percentiles) introduced them.
- **Throughput**: requests completed per second.
- **Concurrency**: how many requests are in flight at the same moment.
- **Utilization**: the fraction of time a resource is busy.

They aren't independent. The next two sections show how they're tied together.

## Little's law

For any system that's stable (work doesn't pile up forever), this holds:

```text
L = λ × W

L  average number of requests in the system (in flight)
λ  arrival rate (requests per second)
W  average time each request spends in the system (seconds)
```

It's an accounting identity, not a model, so it holds whatever the distribution of arrivals or service times. That makes it very practical:

- A service handling 200 requests per second with a mean latency of 50 ms has `200 × 0.05 = 10` requests in flight on average. If it has 8 worker threads, requests are queuing.
- To serve 2,000 requests per second at a mean of 100 ms, you need about `2,000 × 0.1 = 200` concurrent slots: threads, connections, or memory for that many requests.
- If a measuring tool reports numbers that break `L = λW`, the tool is wrong.

Let's watch it hold. This program starts a server with **4 worker threads** whose handler sleeps 10 ms, then drives it with 1, 2, 4, …, 32 clients. Each client sends a request, waits for the answer, and sends the next one:

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

public class Knee {
    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress(8081), 512);
        server.createContext("/work", ex -> {
            try { Thread.sleep(10); } catch (InterruptedException e) { }
            ex.sendResponseHeaders(200, -1);
            ex.close();
        });
        var workers = Executors.newFixedThreadPool(4);   // 4 worker threads
        server.setExecutor(workers);
        server.start();

        var client = HttpClient.newHttpClient();
        var req = HttpRequest.newBuilder(URI.create("http://localhost:8081/work")).build();
        System.out.println("clients  throughput  mean latency  L = throughput x latency");
        for (int clients : new int[] {1, 2, 4, 8, 16, 32}) {
            var done = new AtomicLong();
            var totalNanos = new AtomicLong();
            long end = System.nanoTime() + 3_000_000_000L;
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                for (int c = 0; c < clients; c++) {
                    pool.submit(() -> {
                        while (System.nanoTime() < end) {
                            long t0 = System.nanoTime();
                            client.send(req, HttpResponse.BodyHandlers.discarding());
                            totalNanos.addAndGet(System.nanoTime() - t0);
                            done.incrementAndGet();
                        }
                        return null;
                    });
                }
            }
            double rate = done.get() / 3.0;
            double meanSec = totalNanos.get() / 1e9 / done.get();
            System.out.printf("%7d  %6.0f /s  %9.1f ms  %8.1f%n", clients, rate, meanSec * 1000, rate * meanSec);
        }
        server.stop(0);
        workers.shutdown();
    }
}
```

A typical run on a 10-core laptop:

```
clients  throughput  mean latency  L = throughput x latency
      1      66 /s       15.2 ms       1.0
      2     141 /s       14.3 ms       2.0
      4     313 /s       12.8 ms       4.0
      8     310 /s       25.9 ms       8.0
     16     311 /s       51.9 ms      16.1
     32     315 /s      103.4 ms      32.6
```

Read it in two halves:

- **Up to 4 clients**, throughput rises with every client and latency stays near the service time. (`Thread.sleep(10)` takes a little over 10 ms, and HTTP adds a bit.)
- **From 4 clients on**, the 4 worker threads are always busy. Throughput is stuck near 310 per second, and every extra client only adds **waiting**: latency doubles each time the clients double.

The last column multiplies the measured throughput by the measured latency and gets the number of clients back every time. That's Little's law checking the measurement. The workers were the saturated resource, and past saturation you buy latency, not throughput.

## Why latency explodes near saturation

The test above had clients that politely wait. Real users arrive at random moments, and requests take random amounts of time. Random arrivals at a busy server form a queue even when the server isn't fully used, because sometimes three requests arrive at once.

The simplest model of this is one server, random arrivals, and random service times (queueing theory calls it M/M/1). Its mean time in the system is:

```text
W = 1 / (μ − λ)

μ  service rate (how many requests per second the server can do)
λ  arrival rate
```

You don't have to trust the formula. This simulation pushes two million random requests through one server with a 10 ms mean service time:

```java
import java.util.Arrays;
import java.util.Random;

public class QueueSim {
    public static void main(String[] args) {
        double serviceMs = 10;
        System.out.println("utilization  mean time   p99 time   formula 1/(mu-lambda)");
        for (double u : new double[] {0.5, 0.8, 0.9, 0.95, 0.99}) {
            var rnd = new Random(7);
            double arrivalGapMs = serviceMs / u;               // lambda = u * mu
            int n = 2_000_000;
            double[] times = new double[n];
            double clock = 0, serverFreeAt = 0;
            for (int i = 0; i < n; i++) {
                clock += exp(rnd, arrivalGapMs);               // next arrival
                double start = Math.max(clock, serverFreeAt);  // wait if the server is busy
                serverFreeAt = start + exp(rnd, serviceMs);
                times[i] = serverFreeAt - clock;               // waiting + service
            }
            double mean = Arrays.stream(times).average().orElseThrow();
            Arrays.sort(times);
            double formula = 1 / (1 / serviceMs - 1 / arrivalGapMs);
            System.out.printf("%10.0f%%  %8.0f ms  %7.0f ms  %10.0f ms%n",
                u * 100, mean, times[(int) (n * 0.99)], formula);
        }
    }

    static double exp(Random rnd, double mean) {
        return -mean * Math.log(1 - rnd.nextDouble());
    }
}
```

```
utilization  mean time   p99 time   formula 1/(mu-lambda)
        50%        20 ms       92 ms          20 ms
        80%        50 ms      229 ms          50 ms
        90%       101 ms      467 ms         100 ms
        95%       206 ms      973 ms         200 ms
        99%     1229 ms     5150 ms        1000 ms
```

The output is deterministic (the random generator is seeded), and the simulation matches the formula. (At 99% the simulation needs far more than two million requests to settle, so it's still off.) Look at what happened: **the work per request never changed**. Every request still needs 10 ms on average. Going from 50% to 90% utilization multiplied the mean time by five, and from 90% to 99% by ten more. The p99 is worse still: almost half a second at 90%.

![Latency against utilization](latency-throughput-queueing-curve.svg)

Real systems differ from this model. Several servers sharing one queue soften the curve, and bursty traffic or very variable service times make it worse. But the shape is universal: **flat, then a sharp bend upward near saturation**. That bend is called the **knee**, and you want to operate well to the left of it. [Capacity planning](info:capacity-planning) turns that into instance counts.

```warn header="Many slow-code problems are queueing problems"
A request's latency is **service time** (the work) plus **waiting time** (in a queue for a worker thread, a lock, a database connection, a CPU). Faster code shrinks service time. More capacity, or fewer requests let in at once, shrinks waiting time. A profiler shows only the first. If you only look at code, you'll miss half of the causes.
```

## Percentiles, not averages

[Scalability and percentiles](info:scalability-percentiles) showed why latency is reported as percentiles: a mean mixes fast and slow requests into a number that matches nobody's experience, and a page that fans out to many calls hits the p99 of some call far more often than 1 in 100. [Tail latency](info:tail-latency) goes deeper. For performance work, three reporting rules follow:

- Report **p50, p95, p99, and the maximum**, and look at the whole distribution (a histogram) when you can.
- Report latency **per endpoint and per outcome**. A fast `500` error pulls the median down and looks like an improvement.
- **Never average percentiles.** The average of two hosts' p99s isn't the p99 of their combined traffic. Merge the histograms and compute the percentile from the merged data. Task 3 shows how far off the average can be.

## Summary

- Work from a numeric goal, a measured baseline, evidence of the bottleneck, one change at a time, and a remeasurement. Stop when the goal is met.
- USE (utilization, saturation, errors) for each resource and RED (rate, errors, duration) for each service locate most bottlenecks. Look for the queue.
- Little's law, `L = λW`, links in-flight requests, rate, and latency. Use it to size pools and to sanity-check measurements.
- Past saturation, more load buys latency, not throughput. With random arrivals, latency bends sharply upward well before 100% utilization: 5× from 50% to 90% in the simple model.
- Latency is service time plus waiting time. Profilers see the first, queue metrics see the second.
- Use percentiles, never only the mean, and never average percentiles across hosts or time windows.
