deep: true

---

# Profiling with JFR

This is a deep dive: it goes further into JDK Flight Recorder than [Reading profiles](info:reading-profiles), which is all you need to continue. You can skip it, and the other deep dives after it, and go on with [N+1 queries](info:n-plus-one).

A slow endpoint invites guesses: "it's the regex", "it's the JSON", "it's GC". Guesses are usually wrong, so you record what the program actually does and read that instead. **JDK Flight Recorder (JFR)** is the recorder for the JVM. It's built into the JDK, samples the stacks of running threads, records garbage collections, allocations, lock waits, and I/O as events, and needs no agent and no code change. This article profiles a small service with known problems, reads the results at the level of source lines, and measures what the recorder itself costs.

## The service under test

`GET /search?q=special` scans 2,000 products, keeps those whose name matches a regular expression and contains the query, sorts them by price, and returns the first 100 as JSON lines. Four problems are seeded on purpose, each behind a switch, so that [Measured optimization](info:measured-optimisation) can fix them one at a time:

1. the regular expression is **compiled on every request**,
2. it's **evaluated for every product on every request**, although the result depends only on the product,
3. the sort comparator calls `String.format` **twice per comparison**,
4. the response is built with `body +=` in a loop.

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.Executors;
import java.util.regex.Pattern;

public class Search {
    record Product(int id, String name, long priceCents) {}

    // Which of the four seeded problems are fixed, e.g. -Dfixes=compile,match
    record Fixes(boolean compile, boolean match, boolean sortKey, boolean builder) {
        static Fixes parse(String s) {
            var set = Set.of(s.split(","));
            return new Fixes(set.contains("compile"), set.contains("match"),
                             set.contains("sortkey"), set.contains("builder"));
        }
    }

    static final String REGEX = "^[a-z]+ (special|deluxe) [a-z0-9 ]+$";
    static final Pattern PATTERN = Pattern.compile(REGEX);
    static final List<Product> PRODUCTS = new ArrayList<>();
    static final boolean[] MATCHES;          // per-product regex result, computed once
    static final String[] SORT_KEYS;         // per-product sort key, computed once
    static final String[] LOWER_NAMES;

    static {
        var rnd = new Random(42);
        String[] words = {"lamp", "chair", "table", "desk", "sofa", "shelf", "rug", "bed"};
        for (int i = 0; i < 2_000; i++) {
            String kind = rnd.nextInt(3) == 0 ? "special" : rnd.nextBoolean() ? "deluxe" : "basic";
            String name = words[rnd.nextInt(words.length)] + " " + kind + " model " + i;
            PRODUCTS.add(new Product(i, name, 1_000 + rnd.nextInt(90_000)));
        }
        MATCHES = new boolean[PRODUCTS.size()];
        SORT_KEYS = new String[PRODUCTS.size()];
        LOWER_NAMES = new String[PRODUCTS.size()];
        for (var p : PRODUCTS) {
            MATCHES[p.id()] = PATTERN.matcher(p.name()).matches();
            SORT_KEYS[p.id()] = sortKey(p);
            LOWER_NAMES[p.id()] = p.name().toLowerCase();
        }
    }

    static String sortKey(Product p) {
        return String.format("%010d-%06d", p.priceCents(), p.id());
    }

    static String handle(String q, Fixes f) {
        Pattern pattern = f.compile() ? PATTERN : Pattern.compile(REGEX);        // problem 1
        List<Product> hits = new ArrayList<>();
        for (var p : PRODUCTS) {
            boolean ok = f.match() ? MATCHES[p.id()]                              // problem 2
                                   : pattern.matcher(p.name()).matches();
            String lower = f.match() ? LOWER_NAMES[p.id()] : p.name().toLowerCase();
            if (ok && lower.contains(q)) hits.add(p);
        }
        Comparator<Product> byKey = f.sortKey()                                   // problem 3
            ? Comparator.comparing(p -> SORT_KEYS[p.id()])
            : (a, b) -> sortKey(a).compareTo(sortKey(b));
        hits.sort(byKey);
        var top = hits.subList(0, Math.min(100, hits.size()));
        if (f.builder()) {                                                        // problem 4
            var sb = new StringBuilder(top.size() * 64);
            for (var p : top) appendLine(sb, p);
            return sb.toString();
        }
        String body = "";
        for (var p : top) body += line(p);
        return body;
    }

    static String line(Product p) {
        return "{\"id\":" + p.id() + ",\"name\":\"" + p.name() + "\",\"price\":" + p.priceCents() + "}\n";
    }

    static void appendLine(StringBuilder sb, Product p) {
        sb.append("{\"id\":").append(p.id()).append(",\"name\":\"").append(p.name())
          .append("\",\"price\":").append(p.priceCents()).append("}\n");
    }

    public static void main(String[] args) throws Exception {
        var fixes = Fixes.parse(System.getProperty("fixes", ""));
        var server = HttpServer.create(new InetSocketAddress(8080), 128);
        server.createContext("/search", exchange -> {
            String query = exchange.getRequestURI().getQuery();       // q=special
            String q = query == null ? "" : query.substring(query.indexOf('=') + 1);
            byte[] body = handle(q, fixes).getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/x-ndjson");
            exchange.sendResponseHeaders(200, body.length);
            try (var out = exchange.getResponseBody()) { out.write(body); }
        });
        server.setExecutor(Executors.newFixedThreadPool(8));
        server.start();
        System.out.println("listening on :8080 with " + fixes);
    }
}
```

The load comes from a closed-loop generator: 8 workers, each sending a request and waiting for the answer (closed loop is fine here: we want to keep the server busy, not measure user-facing tail latency; [Load testing](info:load-testing) explains the difference). It discards a warm-up period and checks that **every response body is identical**, because an optimization that changes the answer isn't an optimization:

```java
import java.net.URI;
import java.net.http.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.LongAdder;

// Usage: java LoadGen.java <url> <workers> <warmupSeconds> <measureSeconds>
public class LoadGen {
    public static void main(String[] args) throws Exception {
        var uri = URI.create(args[0]);
        int workers = Integer.parseInt(args[1]);
        long warmup = Long.parseLong(args[2]) * 1_000_000_000L;
        long measure = Long.parseLong(args[3]) * 1_000_000_000L;
        var client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
        var request = HttpRequest.newBuilder(uri).build();

        long start = System.nanoTime(), measureFrom = start + warmup, end = measureFrom + measure;
        var latencies = new ConcurrentLinkedQueue<long[]>();
        var bodyHashes = ConcurrentHashMap.<Integer>newKeySet();
        var errors = new LongAdder();
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int w = 0; w < workers; w++) {
                pool.submit(() -> {
                    long[] mine = new long[2_000_000];
                    int n = 0;
                    while (true) {
                        long t0 = System.nanoTime();
                        if (t0 >= end) break;
                        try {
                            var resp = client.send(request, HttpResponse.BodyHandlers.ofString());
                            long t1 = System.nanoTime();
                            if (resp.statusCode() != 200) { errors.increment(); continue; }
                            if (t0 >= measureFrom) {
                                mine[n++] = t1 - t0;
                                bodyHashes.add(resp.body().hashCode());
                            }
                        } catch (Exception e) {
                            errors.increment();
                        }
                    }
                    latencies.add(Arrays.copyOf(mine, n));
                    return null;
                });
            }
        }
        long[] all = latencies.stream().flatMapToLong(Arrays::stream).sorted().toArray();
        long slow = Arrays.stream(all).filter(t -> t > 100_000_000L).count();
        System.out.printf("requests %d | %.0f req/s | p50 %.1f ms | p99 %.1f ms | p99.9 %.1f ms | max %.1f ms | over 100 ms %d | errors %d | distinct bodies %d%n",
            all.length, all.length / (measure / 1e9), pct(all, 50), pct(all, 99), pct(all, 99.9),
            all[all.length - 1] / 1e6, slow, errors.sum(), bodyHashes.size());
    }

    static double pct(long[] sorted, double p) {
        int i = (int) Math.ceil(p / 100 * sorted.length) - 1;
        return sorted[Math.max(0, i)] / 1e6;
    }
}
```

## Recording a profile

Compile both (`javac -d out Search.java LoadGen.java`), start the server, and let the load run for a few seconds first, so the JIT has compiled the hot code. Profiling a cold JVM "finds" the interpreter and the compiler. Then start a recording on the running process and keep the load going:

```bash
java -cp out Search &
java -cp out LoadGen 'http://localhost:8080/search?q=special' 8 0 5      # warm up
jcmd <pid> JFR.start name=p settings=profile duration=10s filename=p.jfr
java -cp out LoadGen 'http://localhost:8080/search?q=special' 8 0 11
```

`jcmd` with no arguments lists the running JVMs with their process ids; `<pid>` is the one next to `Search`. `settings=profile` samples running threads about every 10 ms and turns on more events than `settings=default` (about every 20 ms, designed to be cheap enough to leave on in production). The JDK's `jfr` tool reads the file. On a 10-core laptop, this run served 2,211 requests per second (p50 3.4 ms, p99 6.9 ms), and the hottest methods were:

```
$ jfr view hot-methods p.jfr

Method                                                              Samples Percent
------------------------------------------------------------------- ------- -------
java.lang.String.charAt(int)                                            711  17.78%
java.util.Formatter$FormatSpecifierParser.parseFlag()                   526  13.16%
java.util.Formatter$FormatSpecifier.print(Formatter, long, Locale)      410  10.26%
java.util.Formatter$FormatSpecifier.conversion(char)                    385   9.63%
java.util.Formatter.format(Locale, String, Object[])                    350   8.75%
java.util.Formatter.format(String, Object[])                            269   6.73%
java.util.regex.Pattern$BmpCharPropertyGreedy.match(...)                249   6.23%
```

## Self time and the caller you can change

That list counts the **top frame** of each sample: the method that was executing at that instant, its **self time**. The top entry, `String.charAt`, isn't something you'd ever change, and it isn't called by your code directly. To find the line *you* can change, attribute each sample to the first frame on its stack that belongs to your code. That's the method's **inclusive time** as seen from your code.

The `jdk.jfr.consumer` API reads recordings from Java, so this takes a few lines:

```java
import java.nio.file.Path;
import java.util.*;
import jdk.jfr.consumer.*;

// Aggregates JFR CPU samples by the first frame in a given class.
// Usage: java ProfileByLine.java recording.jfr Search
public class ProfileByLine {
    public static void main(String[] args) throws Exception {
        String mine = args[1];
        Map<String, Integer> byLine = new TreeMap<>();
        int total = 0, inMine = 0, inRegex = 0;
        for (RecordedEvent e : RecordingFile.readAllEvents(Path.of(args[0]))) {
            if (!e.getEventType().getName().equals("jdk.ExecutionSample")) continue;
            total++;
            var frames = e.getStackTrace().getFrames();
            boolean regex = false;
            for (RecordedFrame f : frames) {
                String cls = f.getMethod().getType().getName();
                if (cls.startsWith("java.util.regex")) regex = true;
                if (cls.startsWith(mine)) {                       // first (innermost) frame in my code
                    inMine++;
                    if (regex) inRegex++;
                    byLine.merge(cls + "." + f.getMethod().getName() + ":" + f.getLineNumber(), 1, Integer::sum);
                    break;
                }
            }
        }
        System.out.printf("samples %d, in %s %.1f%%, regex (inclusive) %.1f%%%n",
            total, mine, 100.0 * inMine / total, 100.0 * inRegex / total);
        final int t = total;
        byLine.entrySet().stream()
            .sorted(Map.Entry.<String, Integer>comparingByValue().reversed()).limit(6)
            .forEach(en -> System.out.printf("%6.1f%%  %s%n", 100.0 * en.getValue() / t, en.getKey()));
    }
}
```

```
$ java ProfileByLine.java p.jfr Search
samples 3998, in Search 99.8%, regex (inclusive) 9.9%
  83.6%  Search.sortKey:46
   9.9%  Search.handle:54
   3.2%  Search.handle:61
   2.0%  Search.handle:55
   0.6%  Search.handle:57
   0.2%  Search.handle:69
```

Now it's a map you can act on. Line 46 is `String.format` in `sortKey`, called twice per comparison by the comparator: **84% of the CPU**. Line 54, the per-product regex match, is about 10%. Line 61 is the sort itself, line 55 `toLowerCase`. The per-request `Pattern.compile` (line 50), the problem most people would fix first because it's the famous Java performance tip, doesn't make the top six. Neither does the `body +=` loop (line 69, 0.2%).

```smart header="Where does the rest of the time go?"
JFR's views name what's hot; they don't draw a flame graph. JDK Mission Control (JMC), a separate desktop application from the OpenJDK project, opens `.jfr` files and shows flame graphs, call trees, and every event type with a timeline. It's the comfortable way to explore a recording. The command line is enough to answer specific questions and to script them.
```

## How far can you trust a percentage?

A profile is a sample. With 3,998 samples, a share of 84% is solid: the statistical uncertainty is around one percentage point. A share of 2% is roughly ±0.5 points, and anything that happens rarely or briefly can be missed entirely. Before you trust a small line, record longer or under more load, or test it directly: switch it off and measure. [Measured optimization](info:measured-optimisation) does exactly that for every line here.

JFR samples threads at arbitrary points, not only at **safepoints** (the places where the JVM can pause threads for its own work), so it avoids the worst bias of older Java profilers, which over-reported code just before safepoint checks. It still only sees what it sampled.

## Allocations

JFR also samples allocations (`jdk.ObjectAllocationSample`), weighted by size. Two views summarize them:

```
$ jfr view allocation-by-site p.jfr

Method                                                  Allocation Pressure
------------------------------------------------------- -------------------
java.lang.Long.toString(long)                                        16.27%
java.util.Formatter$FormatSpecifierParser.parse()                    14.44%
java.lang.AbstractStringBuilder.<init>(int)                          12.08%
java.util.Formatter.parse(String)                                     6.79%
java.util.Formatter$FormatSpecifier.print(Formatter, long, Locale)    6.41%
java.util.Formatter.<init>()                                          5.76%
java.util.ArrayList.grow(int)                                         5.63%
java.util.regex.Pattern.matcher(CharSequence)                         5.17%

$ jfr view allocation-by-class p.jfr

Object Type                                   Allocation Pressure
--------------------------------------------- -------------------
byte[]                                                     33.54%
java.util.Formatter$FormatSpecifier                        14.44%
java.lang.StringBuilder                                    12.17%
java.lang.Object[]                                         11.96%
java.lang.String                                            8.42%
java.util.regex.Matcher                                     5.17%
```

The same culprit again: `String.format` creates a `Formatter`, parses the format string into `FormatSpecifier` objects, and builds strings, every time it's called, thousands of times per request. The garbage shows up in the GC view as 277 young collections in the 10-second recording:

```
$ jfr view gc-pauses p.jfr
Total Pause Time: 155 ms
Number of Pauses: 277
Median Pause Time: 0.525 ms
P99 Pause Time: 1.13 ms
```

Each pause is short; the cost of all that garbage is mostly the CPU the collector spends, which [Garbage collection](info:garbage-collection) looks at.

## What the recorder costs

A profiler that slows the program changes what it measures. On the same laptop, three runs of the load test without a recording and three with a continuous `settings=profile` recording, interleaved:

```
without JFR:  3,228   2,811   2,708 req/s
with JFR:     2,796   2,732   2,692 req/s
```

The medians differ by about 3%, while identical runs *without* JFR differ by up to 19%. On this machine the overhead is lost in the noise, so all we can say is "small". That's the honest form of the claim: state the noise before you state an effect. JFR's `default` settings are designed for always-on use in production, with an overhead the JDK's developers target at about 1%; `profile` collects more and costs more.

## When the profile doesn't explain the latency

A profile tells you where the CPU time goes, not whether CPU time is what limits you. Always read it next to throughput, latency, and utilization. Two checks:

- **Sample count.** With 8 busy threads sampled every 10 ms for 10 seconds, you'd expect several thousand samples. Far fewer means the threads were mostly *not running*: waiting on something the CPU profile can't see.
- **Latency against handler cost.** If the handler costs 1 ms of CPU and requests take 40 ms, the other 39 ms are outside your code.

```smart header="A story from another machine"
When this experiment was first run on a 2-core Linux virtual machine, removing almost all the handler's CPU cost barely moved throughput (174 to 179 requests per second), and the p50 stayed at 44 ms whatever the handler did. The profile had only 255 samples in 10 seconds. The near-constant 40 ms was most likely Nagle's algorithm meeting TCP delayed acknowledgments: the response went out in two small writes and the second waited. Setting `-Dsun.net.httpserver.nodelay=true` (which sets `TCP_NODELAY` on the JDK server's sockets) took the baseline from 174 to about 558 requests per second without touching the handler. The diagnosis was an inference from that one switch, not a packet capture. It didn't reproduce on the macOS laptop used for this article, which shows that such effects depend on the operating system and the client.
```

When the CPU isn't the limit, use the waiting views from [Reading profiles](info:reading-profiles): `jfr view contention-by-site`, `jfr view socket-reads-by-host`, `jcmd <pid> Thread.print` during the slow period, and traces.

## Summary

- JFR is built into the JDK. Record a running JVM with `jcmd <pid> JFR.start settings=profile duration=… filename=…`, after warm-up, and read it with `jfr view`.
- `hot-methods` shows self time, usually in JDK internals. Aggregate samples by the first frame in your own code to find the line you can change: here, `String.format` in a sort comparator took 84% of the CPU.
- Treat small shares with care: a profile is a sample. Confirm small suspects by switching them off and measuring.
- `allocation-by-site`, `allocation-by-class`, and the GC views show where garbage comes from and what it costs.
- Measure the recorder's overhead against your own noise; on this machine it was smaller than the run-to-run variation.
- A profile shows CPU, not waiting. Check sample counts and latency against handler cost before you trust it to explain slowness.
