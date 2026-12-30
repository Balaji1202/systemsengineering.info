deep: true

---

# Measured optimization, one change at a time

This is a deep dive: it fixes, one by one, the problems that [Profiling with JFR](info:profiling-jfr) found in a search service, so read that first. You can skip both and continue with [N+1 queries](info:n-plus-one); the essentials (measure, change one thing, check the output) are in [Reading profiles](info:reading-profiles).

The disciplined version of optimization is: change one thing, rebuild, measure again. Change four things at once and you learn nothing about which one mattered. Here we apply four fixes one at a time, and measure every step two ways: **the whole service under load**, and **the handler alone in a benchmark**. The two disagree, and the disagreement is the most useful part.

## The four fixes

The `Search` service from the JFR article has a switch per problem (`-Dfixes=compile,match,sortkey,builder`):

1. `compile`: use one precompiled `Pattern` instead of compiling it per request.
2. `match`: the regex result depends only on the product, so compute it **once at startup** into a `boolean[]`, together with each product's lowercased name. This is the most important idea in the article: **move work from per request to per process** whenever its input doesn't depend on the request.
3. `sortkey`: precompute each product's sort key once, so the comparator compares two ready strings instead of formatting them (the comparator runs about `n log n` times per request).
4. `builder`: build the response with a `StringBuilder` instead of `+=`.

Before measuring, write the **prediction** from the profile. The JFR article attributed 83.6% of CPU samples to `String.format` in `sortKey`, plus 3.2% to the sort itself; 9.9% to the per-product regex and 2% to `toLowerCase`; and almost nothing to `Pattern.compile` and to `+=`. So: `compile` should save nearly nothing, `match` about 12%, `sortkey` about 85%, and `builder` very little.

## Result 1: the whole service

Cumulative fixes, three runs each with the closed-loop `LoadGen` from the JFR article (8 workers, 3 seconds of warm-up, 8 seconds measured), on a 10-core laptop. The table shows the median of the three runs; every run of every row returned a single distinct body, the same one:

| Fixes on (cumulative) | Requests/s | p50 | p99 |
|---|---|---|---|
| none | 2,341 | 3.1 ms | 5.2 ms |
| compile | 2,439 | 3.0 ms | 5.3 ms |
| + match | 2,618 | 2.9 ms | 4.7 ms |
| + sortkey | 30,651 | 0.3 ms | 0.5 ms |
| + builder | 31,675 | 0.2 ms | 0.4 ms |

**13.5 times the throughput.** One fix did almost all of it, the one the profile pointed at. The row for `compile` is +4%, inside the noise: identical runs of the unfixed service ranged from 1,945 to 2,753 requests per second (the laptop was also running other work).

## Result 2: the handler alone

A load test includes the HTTP server, sockets, the thread hand-off, and the load generator. It can't tell you what the handler itself costs. For that you benchmark the method in a loop. The standard tool on the JVM is **JMH**; the benchmark would look like this:

```java
import java.util.concurrent.TimeUnit;
import org.openjdk.jmh.annotations.*;

@BenchmarkMode(Mode.AverageTime)
@OutputTimeUnit(TimeUnit.MICROSECONDS)
@State(Scope.Benchmark)
@Warmup(iterations = 3, time = 2)
@Measurement(iterations = 5, time = 2)
@Fork(2)
public class HandleBench {
    @Param({"", "compile", "compile,match", "compile,match,sortkey", "compile,match,sortkey,builder"})
    public String fixes;

    Search.Fixes f;
    String query;

    @Setup
    public void setup() {
        f = Search.Fixes.parse(fixes);
        query = "special";              // a field, not a constant, so the JIT can't fold it
    }

    @Benchmark
    public String handle() {
        return Search.handle(query, f);   // returned, so the JIT can't delete the work
    }
}
```

Run with `-prof gc`, JMH also reports `gc.alloc.rate.norm`: bytes allocated per call. [Performance regression testing](info:performance-regression-testing) shows the Maven setup.

```smart header="How these numbers were made"
The environment used for this article had `jmh-core` but not JMH's annotation processor, so the class above was compiled but not run. The numbers below come from a small harness, `Bench.java`, that follows JMH's structure: a separate JVM launch per variant (run 3 times), 3 warm-up iterations of 2 seconds, 5 measured iterations of 2 seconds, every result consumed, and bytes per call read from `ThreadMXBean.getThreadAllocatedBytes`. It's good enough for differences this large; use real JMH for small ones.
```

```java
import java.lang.management.ManagementFactory;

// Usage: java -cp out Bench "compile,match"
public class Bench {
    static int sink;   // consume every result, so the JIT cannot delete the work

    public static void main(String[] args) {
        var fixes = Search.Fixes.parse(args.length > 0 ? args[0] : "");
        for (int i = 0; i < 3; i++) iteration(fixes, 2_000);          // warm-up: 3 x 2 s, discarded
        double[] micros = new double[5];
        for (int i = 0; i < 5; i++) micros[i] = iteration(fixes, 2_000);
        double mean = 0; for (double m : micros) mean += m / micros.length;
        double var = 0;  for (double m : micros) var += (m - mean) * (m - mean) / (micros.length - 1);

        var mx = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long tid = Thread.currentThread().threadId();
        long before = mx.getThreadAllocatedBytes(tid);
        for (int i = 0; i < 1_000; i++) sink += Search.handle("special", fixes).length();
        long bytesPerCall = (mx.getThreadAllocatedBytes(tid) - before) / 1_000;

        System.out.printf("%-26s %9.1f us/op (sd %.1f)   %,10d B/op%n",
            fixes, mean, Math.sqrt(var), bytesPerCall);
    }

    static double iteration(Search.Fixes fixes, long millis) {
        long end = System.nanoTime() + millis * 1_000_000, calls = 0, start = System.nanoTime();
        while (System.nanoTime() < end) {
            sink += Search.handle("special", fixes).length();
            calls++;
        }
        return (System.nanoTime() - start) / 1e3 / calls;
    }
}
```

It calls `Search.handle` directly, so compile it next to `Search` from the JFR article and run it once per variant:

```bash
javac -d out -cp out Bench.java
java -Xmx1g -cp out Bench ""
java -Xmx1g -cp out Bench "compile,match"
```

Medians of three launches with a 1 GB heap:

| Fixes on (cumulative) | Time per call | Allocated per call |
|---|---|---|
| none | 1,367.5 µs | 8,236,688 B |
| compile | 1,357.7 µs | 8,234,984 B |
| + match | 1,192.2 µs | 7,930,984 B |
| + sortkey | 36.1 µs | 314,824 B |
| + builder | 31.3 µs | 25,224 B |

**44 times faster and 327 times less garbage per call.** Now compare with the prediction:

| Fix | Predicted from the profile | Measured |
|---|---|---|
| compile | about 0% | 0.7% (inside the noise) |
| match | about 12% | 12.1% (165 µs of 1,368) |
| sortkey | about 85% | 84.5% (1,156 µs of 1,368) |
| builder | about 0.2% | 0.4% of the original, but 13% of what was left |

The profile was right, line by line. Note the last row: once the big costs are gone, a small constant becomes a large share of what's left. That's why you **re-profile after every step**: the ranking changes.

```smart header="The bytes per call aren't always identical"
The unfixed handler measured 8,493,776 bytes per call in one launch and 8,236,688 in the other two. Allocation counts are exact within a JVM, but the JIT's decisions, including which allocations escape analysis removes, can differ between launches. That's one more reason to benchmark across several launches.
```

## Why 44 times in the handler but 13.5 times in the service?

Amdahl's law, measured. In the final version, the 8 load-generator workers each get a response every 0.25 ms (`8 / 31,675 per second`, Little's law). The handler is 31 µs of that: about **12%**. The other 88% is HTTP parsing, socket reads and writes, thread hand-offs, and the load generator itself, which runs on the same machine. Making the handler another 10 times faster would raise throughput by about 10%.

This answers "when do I stop?": when the part you can still change is a small share of what the user waits for. The next gains here would be architectural (keep-alive tuning, a different server, fewer bytes per response), not algorithmic. And the stated goal, if there was one, has likely been met long before.

## Pitfalls that make benchmark numbers lie

- **Dead-code elimination.** If a benchmark's result is never used, the JIT may delete the computation and you time an empty loop. Always return or consume the result (JMH's `Blackhole` does it for you). Task 1 shows the effect.
- **Constant folding.** If the input is a constant the JIT can see, it may compute the answer at compile time. Read inputs from fields set at setup.
- **No warm-up, one JVM.** The first iterations measure the interpreter; one launch measures one set of JIT decisions. Warm up, and run several launches.
- **Benchmarking something production never does.** One query string, warm caches, a quiet machine. A benchmark answers "how fast is this code on this input", never "how fast is production".
- **Optimizing the wrong thing perfectly.** Fix 1, the famous tip, was worth nothing measurable. Without the profile, it's where most people would have started.

## Summary

- Predict each fix's saving from the profile before measuring, apply fixes one at a time, and measure both the service and the handler.
- The profile's prediction held line by line: the `String.format` comparator was 84.5% of the handler's time; the famous "precompile the regex" fix was worth 0.7%.
- Move work whose input doesn't depend on the request from per request to per process.
- The handler got 44 times faster, the service 13.5 times: the handler became 12% of each request's time, so further handler work stops paying (Amdahl's law).
- Re-profile after each step, check output equivalence on every run, and guard benchmarks against dead-code elimination, constant folding, and missing warm-up.
