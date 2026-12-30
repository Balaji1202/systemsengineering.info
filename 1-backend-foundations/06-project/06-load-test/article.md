# Load test, find the bottleneck, prove the fix

"It feels faster" isn't a result. "p99 went from 180 ms to 60 ms at 2,000 requests per second" is. Performance work follows one discipline: **measure, change one thing, measure again, write the numbers down.**

The [RFC](info:capstone-rfc) promised 2,000 submissions per second with p99 under 100 ms. In this last article of the project we find out whether the scheduler keeps that promise, what breaks first, and how to show a fix actually fixed something.

## The method

1. **Define the goal**, from the RFC.
2. **Measure a baseline** with a repeatable test.
3. **Find the bottleneck.** Don't guess: use metrics, query plans and profiles.
4. **Change one thing.**
5. **Re-run the identical test** and compare.
6. **Write down** the before, the after, and the conditions.

Change one thing at a time. If you change three things and the system gets faster, you don't know which one helped, and one of them may have made it worse.

## Open loop versus closed loop

There are two ways to generate load:

- A **closed-loop** tester runs N virtual users; each sends a request, waits for the response, then sends the next. Apache Bench (`ab`) works like this.
- An **open-loop** tester sends requests at a fixed rate, say 1,500 per second, **whether or not the server keeps up**. Real users behave like this: they don't wait for each other.

The difference matters exactly when it counts. When the server slows down, a closed-loop tester slows down with it: it sends fewer requests, so it never sees the queue that real users would build up. The requests that *would* have waited are simply never sent, and their latency is never recorded. This effect is called **coordinated omission**, and it makes overloaded systems look healthy.

An open-loop tester avoids it, if it measures latency from when each request **should have been sent**, not from when it actually went out.

## A small load generator

Tools like `vegeta`, `k6` (with its arrival-rate executors) and `wrk2` do this well. Writing a small one shows what they measure. `LoadGen.java`, a single-file program using `java.net.http` ([HTTP client](https://balaji1202.github.io/java.info/http-client.html)):

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Arrays;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.locks.LockSupport;

// Open-loop load: send `rate` requests per second for `seconds`, whether or not the server keeps up.
// Usage: java LoadGen.java http://localhost:8080/jobs 1500 5
public class LoadGen {
    public static void main(String[] args) throws Exception {
        URI target = URI.create(args[0]);
        int rate = Integer.parseInt(args[1]);
        int seconds = Integer.parseInt(args[2]);
        int total = rate * seconds;
        long intervalNanos = 1_000_000_000L / rate;

        var client = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .executor(Executors.newVirtualThreadPerTaskExecutor())
                .build();
        var request = HttpRequest.newBuilder(target)
                .timeout(Duration.ofSeconds(10))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString("{\"kind\":\"sleep\",\"payload\":{\"ms\":10}}"))
                .build();

        long[] latencyNanos = new long[total];
        boolean[] ok = new boolean[total];
        var finished = new CountDownLatch(total);
        long start = System.nanoTime();

        for (int i = 0; i < total; i++) {
            long intended = start + i * intervalNanos;          // when this request *should* go out
            long wait = intended - System.nanoTime();
            if (wait > 0) LockSupport.parkNanos(wait);
            int n = i;
            client.sendAsync(request, HttpResponse.BodyHandlers.discarding())
                  .whenComplete((resp, err) -> {
                      latencyNanos[n] = System.nanoTime() - intended;   // measured from the schedule
                      ok[n] = err == null && resp.statusCode() < 400;
                      finished.countDown();
                  });
        }
        finished.await();
        double elapsed = (System.nanoTime() - start) / 1e9;

        long succeeded = 0;
        for (boolean b : ok) if (b) succeeded++;
        long[] sorted = latencyNanos.clone();
        Arrays.sort(sorted);
        System.out.printf("offered %5d rps -> achieved %5.0f rps, success %5.1f%%, p50 %8.1f ms, p99 %8.1f ms%n",
                rate, total / elapsed, 100.0 * succeeded / total,
                percentile(sorted, 50), percentile(sorted, 99));
    }

    static double percentile(long[] sorted, double p) {
        int index = (int) Math.ceil(p / 100 * sorted.length) - 1;
        return sorted[Math.max(0, index)] / 1e6;
    }
}
```

The two lines that matter are marked. `intended` is the schedule, and latency is measured from it: if the generator itself falls behind, that delay counts against the server too, as it would for real users. `sendAsync` means the loop never waits for responses. "Achieved" is requests divided by the time until the last response arrived.

Run it with the target, the rate per second and the duration in seconds: `java LoadGen.java http://localhost:8080/jobs 1500 5`. To warm the API up, run it once for 20 seconds first and ignore that output.

## The test conditions

Everything below ran on one laptop (Apple M5, 10 cores), with Postgres 18 in Docker Desktop, the API on the host, and the load generator on the same machine, competing with them for CPU. Other workloads were running too. **Treat absolute numbers as indicative of this setup only.** What carries over is the *shape* of the results, and you should reproduce them on your own machine.

The API ran with its request logs sent to `/dev/null`, since printing thousands of lines per second to a terminal is a benchmark of the terminal.

## Experiment 0: the cold JVM

The very first run against a freshly started API, 300 requests per second for 5 seconds, with a pool of 2 connections:

```
offered   300 rps -> achieved   199 rps, success  99.1%, p50   2578.8 ms, p99   4294.3 ms
```

The same API a few seconds later handled 500 requests per second with a median of 1.5 ms. The difference is [JIT warm-up](https://balaji1202.github.io/java.info/jit.html) plus first-time class loading and connection setup: at first, the JVM runs interpreted code that's many times slower, and requests queue up behind it. Two lessons: **always warm up before measuring** (all runs below discard a 20-second warm-up), and remember that real deploys put cold instances in front of real users ([Containers](info:containerize#startup-and-warm-up)).

## Experiment 1: a starved connection pool

Each `POST /jobs` borrows a connection from HikariCP for one `INSERT`. We ran the API with `POOL_SIZE=2`, then `POOL_SIZE=20`, offering increasing rates for 5 seconds each, with the laptop otherwise quiet:

```
POOL_SIZE=2
offered  1500 rps -> achieved  1500 rps, success 100.0%, p50      0.8 ms, p99     28.9 ms
offered  3000 rps -> achieved  2842 rps, success 100.0%, p50    156.8 ms, p99    311.2 ms
offered  3000 rps -> achieved  2709 rps, success 100.0%, p50    242.6 ms, p99    535.4 ms
offered  4500 rps -> achieved  2250 rps, success  97.9%, p50   2858.7 ms, p99   5001.0 ms

POOL_SIZE=20
offered  1500 rps -> achieved  1500 rps, success 100.0%, p50      0.8 ms, p99     11.0 ms
offered  3000 rps -> achieved  3000 rps, success 100.0%, p50      0.7 ms, p99      6.0 ms
offered  4500 rps -> achieved  4499 rps, success 100.0%, p50      0.9 ms, p99     28.1 ms
offered  6000 rps -> achieved  5999 rps, success 100.0%, p50      1.0 ms, p99    204.4 ms
```

Read the pool-of-2 rows from the top:

- At 1,500 per second, fine: sub-millisecond median.
- At 3,000 per second, the server falls just short of the offered rate, and the median jumps from under 1 ms to 150 to 250 ms. Nothing failed, but requests are **queueing for a connection**.
- At 4,500 per second, it manages even less than before, and the median request waits almost 3 seconds. Some requests wait in the pool's queue until `POOL_TIMEOUT_MS` (5 seconds, from [The ingestion API](info:ingestion-api)) runs out and fail with `500`: that's the 2.1% failures, and the p99 of exactly 5,001 ms.

The plateau is predictable. **Little's law** says that the number of items in a system equals their arrival rate times the time each spends inside: L = λ × W. Turn it around for a pool: with 2 connections, each held for W seconds per request, the pool can serve at most 2 / W requests per second. A ceiling of about 2,800 per second means each request held its connection for about 2 / 2,800 ≈ 0.7 ms, which fits the sub-millisecond medians at low load. [Latency, throughput and queueing](info:latency-throughput-queueing) builds on this.

With 20 connections the same arithmetic gives a ceiling around 28,000 per second, far beyond anything this laptop can generate, and the test sustained 6,000 per second with a 1 ms median; only the p99 started to rise. The fix was one configuration value. The method found it: see the plateau and the latency jump, form a hypothesis ("the pool is the limit"), check it against Little's law, change one thing, re-test.

```warn header="Noise is part of the result"
We first ran this experiment while the laptop was busy with other heavy work (a load average around 13 on 10 cores). The pool of 2 then topped out at about 1,400 requests per second, half the quiet-machine figure, and one pool-of-20 run at 3,000 per second collapsed with half its requests timing out. Same code, same database. One run proves little: run each configuration several times, report the spread, and suspect the test machine before you suspect the code. A load generator on the same machine as the server is convenient, and it's the first thing to move when numbers matter.
```

```smart header="Bigger isn't always better"
A larger pool helped here because the database had capacity to spare. Each Postgres connection is a process with its own memory, and too many active connections make the database slower overall. Pool sizing is a balance, which [Connection pooling](info:connection-pooling) measures properly.
```

## Experiment 2: a query that gets slower as the table grows

The query that matters most for workers is the claim from [Workers, leases and fencing](info:workers-leases). In development the table has 100 rows and everything is fast. In production it fills with finished jobs. We inserted **one million succeeded jobs and ten queued ones**, ran `ANALYZE`, and looked at the plan of the claim's inner query:

```sql
EXPLAIN (ANALYZE, COSTS OFF)
SELECT id FROM jobs
WHERE (status = 'queued' AND run_at <= now())
   OR (status = 'running' AND lease_until < now())
ORDER BY run_at
FOR UPDATE SKIP LOCKED
LIMIT 1;
```

With the partial index `jobs_runnable` (on `run_at`, only for rows that are `queued` or `running`):

```
 Limit (actual time=0.019..0.020 rows=1.00 loops=1)
   ->  LockRows (actual time=0.019..0.019 rows=1.00 loops=1)
         ->  Index Scan using jobs_runnable on jobs (actual time=0.007..0.008 rows=1.00 loops=1)
 Execution Time: 0.035 ms
```

With no index at all:

```
         ->  Sort (actual time=104.498..104.499 rows=1.00 loops=1)
               ->  Seq Scan on jobs (actual time=104.449..104.451 rows=10.00 loops=1)
                     Rows Removed by Filter: 1000000
 Execution Time: 104.539 ms
```

And with an ordinary index on `run_at`, covering every row:

```
         ->  Index Scan using jobs_run_at on jobs (actual time=751.739..751.739 rows=1.00 loops=1)
               Rows Removed by Filter: 1000000
               Buffers: shared hit=999099 read=3559 written=1783
 Execution Time: 751.769 ms
```

Three lessons (reading plans is covered in [Query plans](info:query-plans)):

1. **The partial index made the claim about 3,000 times faster** than a table scan, and it stays fast however many finished jobs pile up, because it only contains rows that can still run. Its size: 16 kB. The full index on `run_at`: 21 MB.
2. **The ordinary index made things worse than no index.** The planner walked it in `run_at` order to satisfy `ORDER BY ... LIMIT 1`, expecting to find a match early. But the ten queued jobs were the newest, at the very end, so it visited a million index entries and table rows first, and filtered every one of them out. An index existing doesn't mean it helps; only the plan tells you.
3. At ten workers polling a few times a second, a 100 ms claim would keep the database busy doing nothing useful. This kind of problem doesn't exist with 100 rows in development and dominates with a million in production, which is why **realistic data volume is part of a load test**.

## Finding the bottleneck in general

Work down the stack, roughly in this order of suspicion:

1. **Pools and concurrency limits**: connection pools, thread pools, rate limits (Experiment 1).
2. **Database queries**: missing or wrong indexes, [N+1 queries](info:n-plus-one), lock contention ([Locks and deadlocks](info:locks-deadlocks)). Use `EXPLAIN (ANALYZE)`.
3. **CPU in your own code**: use a profiler ([Reading profiles](info:reading-profiles)).
4. **Network and serialization**: payload sizes, chatty calls.
5. **Memory and garbage collection.**

During the test, watch the dashboard from [Observability](info:observability-red). The resource that saturates first usually points at the culprit: in Experiment 1, request latency rose long before the machine ran out of CPU, the signature of waiting for something, here a connection. HikariCP can tell you directly: `pool.getHikariPoolMXBean()` reports active and idle connections and the number of threads waiting for one, and a waiting count above zero under load is a starved pool. Task 3 turns those into metrics.

## Writing it down

A result isn't finished until someone else can trust it. Record:

- **The conditions**: machine, versions (Java 25, Postgres 18), data volume, what else was running, warm-up.
- **The test**: tool, rates, durations, payload.
- **Before and after**, as a table, with the error rate next to the latency.
- **One sentence with numbers**: "Raising the API's connection pool from 2 to 20 raised sustainable throughput from about 2,800 to at least 6,000 submissions per second, and cut the median at 3,000 per second from 150 ms to under 1 ms, on an otherwise idle 10-core laptop with Postgres in Docker."

That sentence is now a fact about your system, with the evidence attached. [Load testing](info:load-testing) takes the method further: ramps, soak tests and testing in production-like environments.

## Summary

- Measure, change one thing, re-measure, record the conditions.
- Use an open-loop load generator and measure latency from the intended send time; closed-loop testers hide overload (coordinated omission).
- Warm up the JVM before measuring: our first cold run was over a thousand times slower at the median.
- A pool of N connections, each held for W seconds, serves at most N / W requests per second (Little's law). Past that, requests queue, then time out.
- Test with realistic data volume. The partial index kept the claim at 0.035 ms with a million finished jobs; a plain index made it 750 ms.
- Run each test several times, and report the spread along with the result.
