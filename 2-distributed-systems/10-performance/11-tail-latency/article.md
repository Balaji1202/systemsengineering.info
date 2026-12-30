# Tail latency

A page that makes many API calls is as slow as its slowest call. Every endpoint's dashboard looks fine, and yet the page often feels slow. The reason is that "the p99 of one backend" quietly becomes "the typical experience of the page" once a request fans out to many calls.

Jeffrey Dean and Luiz André Barroso's paper "The Tail at Scale" (2013) explained why this happens in large systems and what to do about it. This article connects their ideas to the measurements earlier in this chapter.

## Fan-out multiplies the tail

Suppose each backend call has a 1% chance of being slow (it's at or above its own p99). If a request makes **n** calls in parallel and waits for all of them, the chance that at least one is slow is `1 − 0.99ⁿ`:

| Calls per request | Chance at least one is slow |
|---|---|
| 1 | 1% |
| 5 | 4.9% |
| 20 | 18.2% |
| 50 | 39.5% |
| 100 | 63.4% |

With 100 calls, almost two thirds of requests hit at least one p99 call. The backend's p99 has become the page's p50. That's why services that sit behind a fan-out (a search index split across shards, a feed that calls ten services) are judged by their tails, not their medians.

The same arithmetic applies within one service: an endpoint that makes 10 sequential database queries hits the database's p99 on about 10% of requests.

## Where tail latency comes from

Every item on this list showed up somewhere in this tutorial:

- **Queueing near saturation.** Latency bends sharply as utilization rises ([Latency, throughput and queueing](info:latency-throughput-queueing)).
- **Runtime pauses.** Garbage collection, JIT deoptimization, safepoints.
- **Lock and pool contention.** Waiting for a lock, a database connection, or a thread ([Connection pooling](info:connection-pooling)).
- **Periodic background work.** Cache refreshes, compaction, checkpoints, cron jobs, log rotation ([Reading profiles](info:reading-profiles) had one holding a lock).
- **Cold caches.** The first request after a deploy or an eviction pays the full cost.
- **Network effects.** A lost packet waits for TCP's retransmission timer, often hundreds of milliseconds; cross-zone hops add a little to every call.
- **CPU throttling.** A container that uses up its CPU quota is paused until the next period ([cgroups](info:cgroups)).
- **Stragglers.** One slow replica or one overloaded instance among many.
- **Retries.** A timeout followed by a retry costs the timeout plus the retry.
- **Unusual requests.** One customer with 100 times the data, one huge payload, one hot key.
- **Connection setup.** DNS, TCP, and TLS handshakes on a new connection.

The tail isn't random noise. Each slow request has a specific, findable cause. Treat the slowest 0.1% of requests as a set of bugs to investigate, using traces of exactly those requests.

## Reducing the tail

Roughly from cheapest to most involved:

1. **Keep utilization moderate.** Headroom is the cheapest tail fix there is: away from the knee, a burst doesn't create a long queue.
2. **Isolate work by class.** Give latency-critical requests and bulk work separate thread pools, queues, or instances, so a batch export can't fill the pool an interactive request needs. This is the **bulkhead** pattern.
3. **Break up long tasks.** One 2-second operation in a shared queue makes every short request behind it wait (head-of-line blocking). Chunk it.
4. **Shed load early.** Reject or degrade excess requests quickly ([Rate limiting](info:rate-limiting)) instead of letting queues grow.
5. **Set deadlines and propagate them.** When the caller has given up, stop working on its request. Pass the remaining time budget to downstream calls.
6. **Remove slow paths.** Cache and precompute, warm caches before taking traffic, and spread periodic jobs out so they don't all fire at the top of the hour.
7. **Smooth the runtime.** Fewer allocations and a well-sized heap mean fewer and shorter garbage-collection pauses.
8. **Choose timeouts and retries deliberately.** A timeout a little above the dependency's p99, at most one retry, only for idempotent operations, and a total budget for the whole request.

```warn header="Retries can turn a slowdown into an outage"
If a dependency slows down and every caller retries, the dependency suddenly receives twice the load at the moment it can least handle it. Limit retries (one is usually enough), add jitter to the backoff, and use a retry budget, such as "retries may be at most 10% of requests". [Reliability patterns](info:reliability-patterns) covers the mechanics.
```

## Hedged requests

For reads that can go to any of several replicas, there's a technique that attacks the tail directly. Send the request to one replica. If no answer arrives within, say, the p95 latency, send a **second copy** to another replica, and use whichever answers first. Cancel the other.

It works because slowness is usually independent across replicas: one is paused for garbage collection while the other isn't. If each replica is slow 1% of the time, the chance that both copies are slow is about 0.01%. And because the hedge goes out only for the few requests that are already late, the extra load is small.

Here's a simulation. Each replica answers in 5 to 10 ms, but one request in 100 takes 500 ms. The client either waits for the first replica, or hedges after a delay:

```java
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

public class Hedging {
    static final AtomicInteger SENT = new AtomicInteger();
    static final ExecutorService REPLICAS = Executors.newVirtualThreadPerTaskExecutor();

    static Future<String> callReplica(String request) {
        SENT.incrementAndGet();
        return REPLICAS.submit(() -> {
            var rnd = ThreadLocalRandom.current();
            Thread.sleep(rnd.nextInt(100) == 0 ? 500 : 5 + rnd.nextInt(6));  // interruptible "work"
            return "result for " + request;
        });
    }

    static String hedged(String request, long hedgeAfterMs) throws Exception {
        var first = callReplica(request);
        try {
            return first.get(hedgeAfterMs, TimeUnit.MILLISECONDS);         // usually answers in time
        } catch (TimeoutException slow) {
            var second = callReplica(request);                             // the hedge
            var winner = REPLICAS.invokeAny(List.<Callable<String>>of(first::get, second::get));
            first.cancel(true);                                            // cancel the loser
            second.cancel(true);
            return winner;
        }
    }

    public static void main(String[] args) throws Exception {
        for (long hedgeAfter : new long[] {-1, 10, 20}) {
            SENT.set(0);
            var latencies = new ConcurrentLinkedQueue<Long>();
            try (var clients = Executors.newVirtualThreadPerTaskExecutor()) {
                for (int i = 0; i < 20_000; i++) {
                    String req = "q" + i;
                    clients.submit(() -> {
                        long t0 = System.nanoTime();
                        String r = hedgeAfter < 0 ? callReplica(req).get() : hedged(req, hedgeAfter);
                        latencies.add(System.nanoTime() - t0);
                        return r;
                    });
                    if (i % 20 == 19) Thread.sleep(1);                     // about 20 requests per ms
                }
            }
            long[] s = latencies.stream().mapToLong(Long::longValue).sorted().toArray();
            System.out.printf("%-18s p50 %5.1f ms | p99 %6.1f ms | p99.9 %6.1f ms | extra requests %4.1f%%%n",
                hedgeAfter < 0 ? "no hedging" : "hedge after " + hedgeAfter + " ms",
                at(s, 50), at(s, 99), at(s, 99.9), 100.0 * (SENT.get() - s.length) / s.length);
        }
        REPLICAS.shutdownNow();
    }

    static double at(long[] sorted, double p) {
        return sorted[(int) Math.ceil(p / 100 * sorted.length) - 1] / 1e6;
    }
}
```

A typical run on a laptop:

```
no hedging         p50   7.4 ms | p99  500.0 ms | p99.9  504.0 ms | extra requests  0.0%
hedge after 10 ms  p50   8.0 ms | p99   11.5 ms | p99.9   20.2 ms | extra requests 16.1%
hedge after 20 ms  p50   8.0 ms | p99   11.8 ms | p99.9   30.2 ms | extra requests  1.0%
```

Hedging after 20 ms cut the p99 from 500 ms to 12 ms, and the p99.9 from 504 ms to 30 ms, for **1% more requests**. Hedging earlier, at 10 ms, which is close to the normal p90, gained a little more at the p99.9 and cost 16% more requests, because now even ordinary slow-ish requests get a copy. The hedge delay is the knob between tail latency and extra load. A delay around the p95 or p99 of normal latency usually gets most of the benefit for a few percent of load.

This is a simulation: the replicas never get busier from the extra requests, and the slow requests are perfectly independent. In a real system, both assumptions can fail.

```warn header="When hedging is unsafe"
- **Only idempotent requests.** Sending "charge the card" twice is a bug, not an optimization. Reads, or writes with an idempotency key, only.
- **Cancel the loser.** Otherwise every hedge does the full work twice.
- **Cap it.** Under overload, every request is slow, so every request hedges and the load doubles exactly when the system can least afford it. Limit hedges to a small fraction of traffic (for example 5%) and stop hedging when the limit is hit.
- **Slowness must be independent.** If both replicas share the cause (a slow database behind them), the hedge just adds load.
```

Two related ideas from the same paper: **tied requests** send to two servers at once, and whichever starts work first tells the other to drop its copy; **backup requests** are hedging applied inside RPC libraries.

## Measuring the tail properly

- Use **open-loop** load tests long enough to include rare events ([Load testing](info:load-testing)).
- Store **histograms** with fine buckets at the high end, so you can compute p99.9 and merge across hosts.
- Track **per-dependency** latency percentiles, so you know whose tail you're inheriting.
- Keep traces of the slowest requests (trace sampling that favors slow and failed requests), and link a latency spike on a dashboard to example traces.
- Express the goal as a **latency SLO**, such as "99% of requests under 300 ms", and track it with an error budget like any other reliability goal ([SLOs](info:slos)).

## Summary

- Fan-out turns a backend's p99 into a common experience: with 100 calls per request, 63% of requests hit at least one p99 call.
- Tail latency has specific causes: queueing, pauses, contention, background jobs, cold caches, retransmissions, throttling, stragglers, retries, and unusual requests. Find them with traces of the slowest requests.
- Headroom is the cheapest fix. Then isolate work, break up long tasks, shed load, propagate deadlines, and set timeouts and retries with a budget.
- Hedged requests resend a late read to another replica: in the simulation, hedging after 20 ms cut the p99 from 500 ms to 12 ms for 1% more requests.
- Hedge only idempotent operations, cancel the loser, cap the hedge rate, and check that slowness is independent across replicas.
