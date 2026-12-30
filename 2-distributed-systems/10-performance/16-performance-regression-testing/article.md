# Performance regression testing

Performance is lost one innocent pull request at a time: "this PR adds 3 ms to checkout" is easy to approve when nobody sees the total. Only automation keeps it.

The backend adds one difficulty: **noise**. Timings vary from run to run, so a naive "fail if slower than X" check fails randomly. A check that fails randomly is ignored within a week and deleted within a month. So the design question is: which regressions can we catch **exactly**, and which need **statistics**?

## Layer 1: deterministic guards

Many performance regressions are really **count** regressions: more bytes allocated per request, more database queries per request, a bigger response, more calls to a downstream service. Counts can be measured exactly, so the check can be an ordinary assertion that never flakes.

Here's a hot path worth protecting: turning 500 orders into a CSV export.

```java
import java.util.*;

public class CsvExport {
    record Order(long id, String customer, long totalCents, String status) {}

    static final List<Order> ORDERS = new ArrayList<>();
    static {
        var rnd = new Random(1);
        String[] statuses = {"paid", "shipped", "refunded"};
        for (int i = 0; i < 500; i++)
            ORDERS.add(new Order(i, "customer " + rnd.nextInt(2_000), rnd.nextInt(100_000), statuses[rnd.nextInt(3)]));
    }

    // Current version: one pre-sized StringBuilder.
    static String toCsv(List<Order> orders) {
        var sb = new StringBuilder(orders.size() * 40);
        sb.append("id,customer,total,status\n");
        for (var o : orders) {
            sb.append(o.id()).append(',').append(o.customer()).append(',')
              .append(o.totalCents() / 100).append('.');
            long cents = o.totalCents() % 100;
            if (cents < 10) sb.append('0');
            sb.append(cents).append(',').append(o.status()).append('\n');
        }
        return sb.toString();
    }

    // A "harmless refactor" someone might submit: string concatenation in the loop.
    static String toCsvConcat(List<Order> orders) {
        String csv = "id,customer,total,status\n";
        for (var o : orders) {
            csv += o.id() + "," + o.customer() + "," + o.totalCents() / 100 + "."
                 + String.format("%02d", o.totalCents() % 100) + "," + o.status() + "\n";
        }
        return csv;
    }
}
```

`toCsvConcat` reads nicely and returns the same text. It also copies the whole growing string on every `+=`, so its cost grows with the square of the number of rows. A guard can catch that without timing anything: the JVM counts the bytes each thread allocates, and `com.sun.management.ThreadMXBean` exposes the counter.

```java
import java.lang.management.ManagementFactory;
import java.util.function.Supplier;

public class AllocationGuard {
    static final long BUDGET = 48 * 1024;          // bytes per export: about a third above today's 35,824

    static long bytesPerCall(Supplier<String> work) {
        var mx = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long id = Thread.currentThread().threadId();
        for (int i = 0; i < 5_000; i++) work.get();                 // warm up: let the JIT settle
        long before = mx.getThreadAllocatedBytes(id);
        for (int i = 0; i < 1_000; i++) work.get();
        return (mx.getThreadAllocatedBytes(id) - before) / 1_000;
    }

    public static void main(String[] args) {
        for (int trial = 1; trial <= 5; trial++) {
            long fast = bytesPerCall(() -> CsvExport.toCsv(CsvExport.ORDERS));
            long slow = bytesPerCall(() -> CsvExport.toCsvConcat(CsvExport.ORDERS));
            System.out.printf("trial %d: toCsv %,d B/call %s | toCsvConcat %,d B/call %s%n", trial,
                fast, fast <= BUDGET ? "PASS" : "FAIL", slow, slow <= BUDGET ? "PASS" : "FAIL");
        }
    }
}
```

Compile both classes and run the guard: `javac -d out CsvExport.java AllocationGuard.java`, then `java -cp out AllocationGuard`.

```
trial 1: toCsv 35,824 B/call PASS | toCsvConcat 4,159,312 B/call FAIL
trial 2: toCsv 35,824 B/call PASS | toCsvConcat 4,159,312 B/call FAIL
trial 3: toCsv 35,824 B/call PASS | toCsvConcat 4,159,312 B/call FAIL
trial 4: toCsv 35,824 B/call PASS | toCsvConcat 4,159,312 B/call FAIL
trial 5: toCsv 35,824 B/call PASS | toCsvConcat 4,159,312 B/call FAIL
```

**Identical in every trial, to the byte.** No timing can ever be that stable. The "refactor" allocates 116 times as much and fails loudly; the budget has about a third of headroom, so small, harmless changes pass. In a project this goes into a JUnit test with `assertTrue(bytes <= BUDGET, ...)`, runs in well under a second, and runs on every pull request.

Other guards in the same spirit:

- **Query count per request**: wrap the `Connection` or `DataSource` and assert "at most 3 queries" for an endpoint ([N+1 queries](info:n-plus-one), task 1). It catches N+1 on a laptop, where the timing would look fine.
- **Response size**: assert the JSON for a fixed fixture stays under a byte budget.
- **Downstream calls**: assert a hot method calls a client at most once.
- **Output hash**: a hash of the response for fixed input, so an "optimization" that changes the answer fails ([Reading profiles](info:reading-profiles) explained why equivalence matters).

```warn header="Allocation counts depend on the JDK"
The number depends on the JDK version and on the JIT's escape analysis, which can remove allocations. Even how you launch matters: the same code run as `java AllocationGuard.java`, from source, measured 35,800 bytes per call instead of 35,824, just as stable. Measure after a warm-up, measure only the current thread (the code must run on it), and pin the JDK version in CI. When you upgrade the JDK, re-measure and update the budget in a commit that says why.
```

## Layer 2: timing, with statistics

Some regressions are only time: a slower algorithm that allocates the same. For those you need repeated measurements and a real comparison, not "the new number is bigger".

The tool for Java microbenchmarks is **JMH** (the Java Microbenchmark Harness, from the OpenJDK project). It handles what hand-written timing loops get wrong: it warms up before measuring, runs each benchmark in several freshly launched JVMs (**forks**) so one lucky or unlucky JIT decision doesn't decide the result, keeps the JIT from deleting work whose result isn't used, and reports error bars. Its `-prof gc` option also reports bytes allocated per operation. A benchmark is a class with annotations:

```java
import java.util.concurrent.TimeUnit;
import org.openjdk.jmh.annotations.*;

@BenchmarkMode(Mode.AverageTime)
@OutputTimeUnit(TimeUnit.MICROSECONDS)
@State(Scope.Benchmark)
@Warmup(iterations = 2, time = 1)
@Measurement(iterations = 5, time = 1)
@Fork(8)                                   // 8 separate JVM launches
public class CsvBench {
    @Benchmark
    public String toCsv() {
        return CsvExport.toCsv(CsvExport.ORDERS);   // returned, so the JIT can't remove the work
    }
}
```

JMH needs two Maven dependencies, the second being an annotation processor that generates the benchmark code at compile time:

```xml
<dependency>
    <groupId>org.openjdk.jmh</groupId>
    <artifactId>jmh-core</artifactId>
    <version>1.37</version>
</dependency>
<dependency>
    <groupId>org.openjdk.jmh</groupId>
    <artifactId>jmh-generator-annprocess</artifactId>
    <version>1.37</version>
    <scope>provided</scope>
</dependency>
```

```smart header="How the numbers below were made"
The environment used for this article had `jmh-core` but not the annotation processor, so the benchmark above was compiled but not run. The measurements below come from a small hand-written harness that copies JMH's structure: 2 one-second warm-up iterations, 5 one-second measured iterations, the result consumed, and each run in its own JVM launch. It has none of JMH's protections against subtler JIT effects, which is fine for this noise study and not a reason to skip JMH in a real project.
```

### How noisy is "the same code"?

The experiment: three variants, each launched 8 times, **interleaved** (A, A2, B, A, A2, B, …) so that anything else happening on the machine affects all three equally:

- **A**: `toCsv` on 500 orders.
- **A2**: exactly the same code again.
- **B**: a small regression: 510 orders, 2% more work.

Each launch prints its mean time per call. On a shared 10-core laptop, the 24 runs gave:

```
A : 6.952 6.822 6.999 6.889 6.658 7.091 6.951 6.901   mean 6.908 µs, sd 0.129 (cv 1.9%)
A2: 6.793 6.896 6.823 6.804 6.828 7.173 7.098 6.907   mean 6.915 µs, sd 0.143 (cv 2.1%)
B : 7.104 6.972 7.204 7.090 6.852 7.078 7.085 7.280   mean 7.083 µs, sd 0.131 (cv 1.8%)
```

Each variant's runs spread over about 6%, three times the size of the regression we're looking for.

### Comparing properly: a permutation test

The question "is B really slower than A?" has a simple, assumption-light test. If the label didn't matter, any split of the 16 runs into two groups of 8 would be as likely as the real one. Shuffle the labels many times, and count how often a random split shows a difference at least as large as the real one. That fraction is the **p-value**:

```java
import java.nio.file.*;
import java.util.*;

// Reads "label value" lines and compares two labels with a permutation test.
// Usage: java Compare.java runs.txt A B
public class Compare {
    public static void main(String[] args) throws Exception {
        var groups = new HashMap<String, List<Double>>();
        for (String line : Files.readAllLines(Path.of(args[0]))) {
            String[] parts = line.trim().split("\\s+");
            groups.computeIfAbsent(parts[0], k -> new ArrayList<>()).add(Double.parseDouble(parts[1]));
        }
        double[] x = toArray(groups.get(args[1])), y = toArray(groups.get(args[2]));
        System.out.printf("%s: mean %.3f, sd %.3f (cv %.1f%%)%n", args[1], mean(x), sd(x), 100 * sd(x) / mean(x));
        System.out.printf("%s: mean %.3f, sd %.3f (cv %.1f%%)%n", args[2], mean(y), sd(y), 100 * sd(y) / mean(y));

        double observed = Math.abs(mean(x) - mean(y));
        double[] all = new double[x.length + y.length];
        System.arraycopy(x, 0, all, 0, x.length);
        System.arraycopy(y, 0, all, x.length, y.length);
        var rnd = new Random(1);
        int asExtreme = 0, shuffles = 20_000;
        for (int s = 0; s < shuffles; s++) {
            for (int i = all.length - 1; i > 0; i--) {               // shuffle the labels
                int j = rnd.nextInt(i + 1);
                double t = all[i]; all[i] = all[j]; all[j] = t;
            }
            double diff = Math.abs(mean(Arrays.copyOfRange(all, 0, x.length))
                                 - mean(Arrays.copyOfRange(all, x.length, all.length)));
            if (diff >= observed) asExtreme++;
        }
        System.out.printf("difference %+.2f%%, p = %.4f%n",
            100 * (mean(y) - mean(x)) / mean(x), (double) asExtreme / shuffles);
    }

    static double[] toArray(List<Double> l) { return l.stream().mapToDouble(Double::doubleValue).toArray(); }
    static double mean(double[] a) { return Arrays.stream(a).average().orElseThrow(); }
    static double sd(double[] a) {
        double m = mean(a), s = 0;
        for (double v : a) s += (v - m) * (v - m);
        return Math.sqrt(s / (a.length - 1));
    }
}
```

`runs.txt` holds one run per line, the label and the mean time, in the order they ran. The 24 runs above:

```text
A 6.952
A2 6.793
B 7.104
A 6.822
A2 6.896
B 6.972
A 6.999
A2 6.823
B 7.204
A 6.889
A2 6.804
B 7.090
A 6.658
A2 6.828
B 6.852
A 7.091
A2 7.173
B 7.078
A 6.951
A2 7.098
B 7.085
A 6.901
A2 6.907
B 7.280
```

```
$ java Compare.java runs.txt A A2
difference +0.11%, p = 0.9117

$ java Compare.java runs.txt A B
difference +2.54%, p = 0.0173
```

A against A2, the same code: a 0.1% difference with p = 0.91, "no evidence of a difference", which is correct. This **A/A test** is how you learn your method's false-alarm behavior before trusting it. A against B: 2.5% slower with p = 0.017, so with 8 runs per side the 2% regression is detected, though not overwhelmingly. More runs, or a quieter machine, would sharpen it.

Now the trap. Compare **one run against one run**, as a naive CI step would. Over all 64 pairs of single runs, the *same code* (A2) looked more than 1% slower than A in **23 of 64 pairs (36%)**, and the real 2% regression was flagged in 49 of 64 (77%). A single-run gate at 1% fails one build in three for nothing and still misses almost a quarter of real regressions. That's how performance CI gets switched off.

Rules that follow:

- Run **base and candidate on the same machine, in the same job, interleaved.** Never compare against a number recorded last week on another machine.
- Use **several JVM launches**, not only several iterations in one JVM; the launch-to-launch variation is the part iterations hide.
- Report the **difference and the p-value**, and gate on both: "slower by more than 3% and p < 0.01".
- A whole-service load test varies far more between identical runs (often ±10% on shared hardware) than this microbenchmark. Use it to watch trends, not to pass or fail a 2% change.

## Layer 3: the pipeline

1. **Every pull request (fast, blocking):** unit tests plus deterministic guards: allocation budgets, query counts, response sizes, output hashes. Seconds, and never flaky.
2. **Pull requests that touch hot code (slower, advisory):** JMH base against candidate, at least 5 to 8 forks each, interleaved on the same runner, with the difference and p-value posted as a comment. A human decides; the check blocks only above a large threshold.
3. **Nightly (not blocking):** an open-loop service load test ([Load testing](info:load-testing)) on a dedicated machine with realistic data, appended to a time series. Alert on sustained drift (several nights in a row), not on one bad night.
4. **Production:** latency SLOs and dashboards per release, the last line of defense ([SLOs](info:slos)). Continuous profiling, where available, shows a changed profile right after a deploy.

Write the budgets down next to the code, as numbers: "CSV export: at most 48 KB allocated per 500 orders; orders endpoint: at most 3 queries; search p99 under 50 ms at 500 requests per second on the reference machine". A budget nobody wrote down can't be enforced.

```warn header="Don't tune the threshold until the build is green"
When a timing check flakes, the tempting fix is a looser threshold. That hides real regressions. Fix the noise instead (more launches, interleaving, a dedicated runner), or turn the check into a deterministic one. And when a budget fails, don't just raise it: re-baseline only with a one-line reason in the commit.
```

## Summary

- Prefer deterministic guards: bytes allocated per call, queries per request, response sizes, and output hashes are exact, so they can block every pull request without flaking.
- The allocation guard gave 35,824 bytes per call in every trial, and caught a "harmless" `+=` refactor that allocated 116 times as much.
- For timing, use JMH (warm-up, forks, error bars), run base and candidate interleaved on the same machine, and compare with a statistical test. An A/A test shows your false-alarm rate.
- Single-run comparisons are noise: identical code looked more than 1% slower in 36% of pairs.
- Layer it: guards on every PR, benchmarks on hot-path PRs, nightly load tests for trends, and SLOs in production. Write budgets down as numbers.
