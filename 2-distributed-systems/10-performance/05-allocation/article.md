deep: true

---

# Allocation: what garbage costs

This is a deep dive: it builds on the allocation views in [Profiling with JFR](info:profiling-jfr) and looks at where a handler's garbage comes from and what it costs. You can skip it and continue with [N+1 queries](info:n-plus-one).

Objects that live for one request still have to be cleaned up by the garbage collector. A handler that creates megabytes of short-lived objects per request makes the collector run constantly, and the CPU it uses is CPU your requests don't get. The heap and stack basics are in java.info's [Memory: stack and heap](https://balaji1202.github.io/java.info/memory.html) and [Garbage collection](https://balaji1202.github.io/java.info/garbage-collection.html); this article measures.

## Allocating is cheap, collecting isn't

Each thread allocates inside its own **TLAB** (thread-local allocation buffer), a chunk of the young generation reserved for it. Allocation is moving a pointer forward and zeroing the memory: a few nanoseconds. The cost comes later:

- The young generation fills up, and a **young collection** runs. It copies the objects that are still alive and throws the rest away. Its cost grows with what *survives*, not with what died, so short-lived garbage is cheap to collect, but the more you produce, the more often collections run.
- Each collection uses CPU, often on several threads, that your requests would otherwise use.
- Fresh memory has to be written into the CPU caches, pushing out data your code was using.

The unfixed search service from the JFR article made this visible: `String.format` in a comparator produced so much garbage that the 10-second recording contained **277 young collections**, each about half a millisecond. No single pause was a problem; the total CPU was. [Garbage collection](info:garbage-collection) measures that cost under different collectors.

So the number to watch is not "how long does `new` take" but **bytes allocated per request**. It depends only on the code and the input, not on how busy the machine is, so it's a stable number you can compare between versions. (Allocation *rate*, in megabytes per second, changes with throughput, so it's a poor number to compare.)

## Counting bytes per call

The JDK tracks how many bytes each thread has allocated. `com.sun.management.ThreadMXBean.getThreadAllocatedBytes` reads that counter, which is all a measurement needs: read it, call the code many times, read it again. JMH's `-prof gc` reports the same number as `gc.alloc.rate.norm`.

This program measures six common ways of doing the same small jobs, for 500 prices:

```java
import java.lang.management.ManagementFactory;
import java.util.*;
import java.util.function.IntSupplier;

// Bytes allocated per call for common patterns, measured after warm-up.
public class Sources {
    static final long[] PRICES = new Random(1).longs(500, 100, 100_000).toArray();
    static long sink;

    static String concat() {                       // += in a loop
        String s = "";
        for (long p : PRICES) s += p + ",";
        return s;
    }
    static String builder() {                      // one StringBuilder, default capacity
        var sb = new StringBuilder();
        for (long p : PRICES) sb.append(p).append(',');
        return sb.toString();
    }
    static String presized() {                     // StringBuilder sized for the result
        var sb = new StringBuilder(PRICES.length * 7);
        for (long p : PRICES) sb.append(p).append(',');
        return sb.toString();
    }
    static String format() {                       // String.format per item
        var sb = new StringBuilder(PRICES.length * 7);
        for (long p : PRICES) sb.append(String.format("%d,", p));
        return sb.toString();
    }
    static long boxed() {                          // List<Long>
        List<Long> list = new ArrayList<>();
        for (long p : PRICES) list.add(p * 3);
        long t = 0; for (Long v : list) t += v;
        return t + list.size();
    }
    static long primitive() {                      // long[]
        long[] a = new long[PRICES.length];
        for (int i = 0; i < a.length; i++) a[i] = PRICES[i] * 3;
        long t = 0; for (long v : a) t += v;
        return t + a.length;
    }

    public static void main(String[] args) {
        var mx = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long id = Thread.currentThread().threadId();
        Map<String, IntSupplier> cases = new LinkedHashMap<>();
        cases.put("s += p + \",\"", () -> concat().length());
        cases.put("StringBuilder", () -> builder().length());
        cases.put("StringBuilder(3500)", () -> presized().length());
        cases.put("String.format per item", () -> format().length());
        cases.put("List<Long>", () -> (int) boxed());
        cases.put("long[]", () -> (int) primitive());
        for (var e : cases.entrySet()) {
            for (int i = 0; i < 20_000; i++) sink += e.getValue().getAsInt();     // warm up
            long b0 = mx.getThreadAllocatedBytes(id), t0 = System.nanoTime();
            for (int i = 0; i < 20_000; i++) sink += e.getValue().getAsInt();
            long ns = System.nanoTime() - t0, bytes = mx.getThreadAllocatedBytes(id) - b0;
            System.out.printf("%-24s %,10.0f B/call %8.1f us/call%n", e.getKey(), bytes / 20_000.0, ns / 20_000.0 / 1e3);
        }
    }
}
```

A typical run on a 10-core laptop with Java 25 (the byte counts were identical in every run; the times vary by a few percent):

```
s += p + ","                761,648 B/call     16.0 us/call
StringBuilder                12,320 B/call      1.9 us/call
StringBuilder(3500)           6,496 B/call      1.8 us/call
String.format per item      202,500 B/call     31.1 us/call
List<Long>                   18,736 B/call      1.4 us/call
long[]                        4,016 B/call      0.2 us/call
```

What each line teaches:

- **`+=` in a loop** copies the whole string so far on every iteration: 500 iterations of a growing string make 760 KB of garbage to produce a 3 KB result. The cost is quadratic in the length.
- **`StringBuilder`** grows its internal array by doubling, leaving the smaller arrays behind as garbage. Sizing it for the expected result halves the bytes. A small win; take it when the size is easy to guess.
- **`String.format`** parses its format string on every call and creates a `Formatter` and several helper objects: about 400 bytes per item, and the slowest line in the table. It's fine for a log line; it doesn't belong in a loop that runs thousands of times per request.
- **`List<Long>`** stores each value as a separate `Long` object (16 bytes each, plus a reference in the list's array), plus the array copies when the list grows. A `long[]` holds the same values in 8 bytes each, in one allocation, and is 7 times faster to fill and sum.

```smart header="Allocation is not the whole difference"
The time column mixes two effects: allocating less, and doing less work. `+=` copies about 760 KB of characters per call; `String.format` parses a format string 500 times. You can't separate "the cost of allocating" from these numbers, and you don't need to. Bytes per call tells you how much garbage a version leaves for the collector, which costs CPU on top of the times shown here.
```

## Does `new` always allocate?

No. The JIT performs **escape analysis**: if it can prove that an object never leaves the method that created it (it isn't returned, stored in a field, or passed somewhere it might be kept), it can replace the object with its fields as plain local values. The allocation disappears.

```java
import java.lang.management.ManagementFactory;

// Does `new` always allocate? Measure bytes per call after the JIT has warmed up.
public class EscapeDemo {
    record Point(long x, long y) {}
    static Point sink;                 // a static field: anything stored here escapes
    static long total;

    static long local(long a, long b) {
        var p = new Point(a, b);       // never leaves this method
        return p.x() + p.y();
    }

    static long escaping(long a, long b) {
        var p = new Point(a, b);
        sink = p;                      // stored where other code can reach it
        return p.x() + p.y();
    }

    public static void main(String[] args) {
        var mx = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long id = Thread.currentThread().threadId();
        for (int round = 0; round < 3; round++) {
            for (int i = 0; i < 10_000_000; i++) { total += local(i, i); total += escaping(i, i); }  // warm up
            long before = mx.getThreadAllocatedBytes(id);
            for (int i = 0; i < 10_000_000; i++) total += local(i, i);
            long localBytes = mx.getThreadAllocatedBytes(id) - before;
            before = mx.getThreadAllocatedBytes(id);
            for (int i = 0; i < 10_000_000; i++) total += escaping(i, i);
            long escapingBytes = mx.getThreadAllocatedBytes(id) - before;
            System.out.printf("round %d: local %.2f B/call, escaping %.2f B/call%n",
                round, localBytes / 1e7, escapingBytes / 1e7);
        }
    }
}
```

```
round 0: local 0.00 B/call, escaping 32.00 B/call
round 1: local 0.00 B/call, escaping 32.00 B/call
round 2: local 0.00 B/call, escaping 32.00 B/call
```

The same `new Point(a, b)` costs nothing in one method and 32 bytes (an object header, two `long`s, and padding) in the other. Two practical consequences:

- Small, short-lived objects that stay inside a method, such as records used to return two values from a helper the JIT inlines, are often free. Don't contort your code to avoid them.
- You can't read allocation off the source. Escape analysis depends on inlining, which depends on method size and on what the JIT has seen at run time. Measure the bytes per call.

## Finding the allocators in a running service

The benchmark measures code you already suspect. To find the suspects in a running service, use JFR's allocation sampling, as in the JFR article: `jfr view allocation-by-site` and `allocation-by-class` rank where bytes are allocated, weighted by size. For the unfixed search service, `Formatter` internals and `StringBuilder` arrays made up most of the list, pointing at the same `String.format` line as the CPU profile.

That's common: code that allocates a lot also burns CPU doing it, so the CPU profile and the allocation profile often agree. When they don't, the allocation profile catches what the CPU profile misses: the cost that will be paid later by the collector, on other threads.

## Reusing buffers

If a handler needs a large temporary buffer per request, you can keep one per thread instead, in a `ThreadLocal`. This program compares that with `new byte[64 * 1024]` per call, in a loop that writes 2,000 bytes into the buffer:

```java
import java.lang.management.ManagementFactory;
import java.util.Arrays;

// A 64 KB buffer per call, fresh or reused from a ThreadLocal.
public class BufferReuse {
    static final ThreadLocal<byte[]> BUFFER = ThreadLocal.withInitial(() -> new byte[64 * 1024]);
    static long sink;

    static long fresh(int seed) {
        byte[] buf = new byte[64 * 1024];
        return fill(buf, seed);
    }

    static long reused(int seed) {
        byte[] buf = BUFFER.get();
        Arrays.fill(buf, (byte) 0);          // must be cleared: the last request's bytes are still there
        return fill(buf, seed);
    }

    static long fill(byte[] buf, int seed) {  // the "request" writes 2,000 bytes and reads them back
        long sum = 0;
        for (int i = 0; i < 2_000; i++) buf[i] = (byte) (seed + i);
        for (int i = 0; i < 2_000; i++) sum += buf[i];
        return sum;
    }

    public static void main(String[] args) {
        var mx = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long id = Thread.currentThread().threadId();
        for (int i = 0; i < 200_000; i++) sink += fresh(i) + reused(i);       // warm up
        for (int round = 0; round < 3; round++) {
            for (String v : new String[] {"fresh", "reused"}) {
                long b0 = mx.getThreadAllocatedBytes(id), t0 = System.nanoTime();
                for (int i = 0; i < 200_000; i++) sink += v.equals("fresh") ? fresh(i) : reused(i);
                long ns = System.nanoTime() - t0, bytes = mx.getThreadAllocatedBytes(id) - b0;
                System.out.printf("round %d %-7s %5d ns/call %,10.1f B/call%n",
                    round, v, ns / 200_000, bytes / 200_000.0);
            }
        }
    }
}
```

A typical run, three rounds after warm-up:

```
round 0 fresh    1776 ns/call   65,552.0 B/call
round 0 reused   1279 ns/call        0.0 B/call
round 1 fresh    1706 ns/call   65,552.0 B/call
round 1 reused   1267 ns/call        0.0 B/call
round 2 fresh    1656 ns/call   65,552.0 B/call
round 2 reused   1228 ns/call        0.0 B/call
```

64 KB less garbage per call, but only about a quarter faster in this loop: the fresh array has to be zeroed by the JVM, and the reused one by `Arrays.fill`, so both still write 64 KB per call. The main saving is the garbage the collector no longer has to deal with, which a single-threaded loop on a quiet machine barely shows. Under load, with many threads allocating at once, fewer bytes means fewer collections.

Reuse has real costs, and they're why it should be the last tool you reach for:

- **Stale data.** A buffer that isn't cleared hands the previous request's bytes to the next request, potentially another user's. That's a security bug, not a performance bug. Every reused buffer needs a test that proves it comes back clean (task 2).
- **Pinned memory.** A 64 KB buffer per thread is 13 MB for a 200-thread pool, kept forever, whether or not the threads are busy.
- **Virtual threads.** With [virtual threads](https://balaji1202.github.io/java.info/virtual-threads.html), a server may create a new thread per request, so a `ThreadLocal` buffer is allocated per request anyway, and you've added complexity for nothing. A small shared pool (a bounded queue of buffers) works with either kind of thread.
- **Small objects.** For objects of a few dozen bytes, allocating is cheaper than any pool. Only reuse large objects, and only after a measurement says they matter.

## Leaks: objects that stay reachable

Java has no "forgot to free". A leak is an object that is still **reachable** from a live reference when it shouldn't be: a static map that only grows, a cache without a limit, a listener never removed. The collector can't free it, so the live heap grows until the JVM throws `OutOfMemoryError`.

This "request log" keeps 1 KB of context per request id and never removes anything:

```java
import java.util.*;

// A "request log" that keeps 1 KB of context per request id.
// Usage: java -Xmx128m RequestLog.java leak|lru
public class RequestLog {
    static final Map<String, byte[]> LEAK = new HashMap<>();
    static final Map<String, byte[]> LRU = new LinkedHashMap<>(16, 0.75f, true) {       // access order
        protected boolean removeEldestEntry(Map.Entry<String, byte[]> eldest) {
            return size() > 10_000;                                                   // the bound
        }
    };

    public static void main(String[] args) throws Exception {
        Map<String, byte[]> log = args[0].equals("leak") ? LEAK : LRU;
        long slowdown = args.length > 1 ? Long.parseLong(args[1]) : 0;
        int i = 1;
        try {
            for (; i <= 400_000; i++) {
                log.put("req-" + i, new byte[1024]);
                if (i % 20_000 == 0) {
                    System.gc();                               // measure what's still reachable
                    var rt = Runtime.getRuntime();
                    System.out.printf("%,7d requests: live heap %4d MB%n", i, (rt.totalMemory() - rt.freeMemory()) >> 20);
                }
                if (slowdown > 0 && i % 1_000 == 0) Thread.sleep(slowdown);
            }
            System.out.println("done");
        } catch (OutOfMemoryError e) {
            LEAK.clear();                                  // free memory so we can print
            System.out.printf("OutOfMemoryError after %,d requests%n", i);
        }
    }
}
```

```
$ java -Xmx128m RequestLog.java leak
 20,000 requests: live heap   25 MB
 40,000 requests: live heap   47 MB
 60,000 requests: live heap   69 MB
 80,000 requests: live heap   91 MB
100,000 requests: live heap  113 MB
OutOfMemoryError after 113,670 requests

$ java -Xmx128m RequestLog.java lru
...
360,000 requests: live heap   14 MB
380,000 requests: live heap   14 MB
400,000 requests: live heap   14 MB
done
```

A straight line, about 1.1 KB per request, then death. The bounded version runs to the end, 400,000 requests, with a flat heap. That's the shape to look for on a dashboard: **the live heap after each full collection**, rising and never coming back down. A heap that rises and falls in a sawtooth is normal; the low points are what matter.

### Finding the leak in a running process

`jcmd <pid> GC.class_histogram` forces a full collection and then counts the objects that are still reachable, by class. One histogram tells you little; two, a few seconds or minutes apart, tell you what's growing. The leaking program, run with a larger heap and slowed down (the second argument is a pause in milliseconds after every 1,000 requests), gave:

```bash
java -Xmx1g RequestLog.java leak 50 &
jcmd <pid> GC.class_histogram | head -6       # now, and again a few seconds later
```


```
first histogram:
   1:        228042      117203864  [B (java.base@25.0.5.1)
   2:        111814        3578048  java.util.HashMap$Node (java.base@25.0.5.1)
   3:        118961        2855064  java.lang.String (java.base@25.0.5.1)

a few seconds later:
   1:        440042      230835864  [B (java.base@25.0.5.1)
   2:        217814        6970048  java.util.HashMap$Node (java.base@25.0.5.1)
   3:        224961        5399064  java.lang.String (java.base@25.0.5.1)
```

(`[B` is the JVM's name for `byte[]`.) Between the two, `HashMap$Node` and `String` each grew by 106,000, and `byte[]` by 212,000: exactly two per entry, the 1 KB value and the bytes inside the key string. Three classes growing in lockstep, with `HashMap$Node` among them, is the fingerprint of a map that only grows.

The histogram says *what* is growing, not *who holds it*. For that, take a heap dump and open it in a heap analyzer, which shows the path from a GC root (here, the static field `LEAK`) to the objects. java.info's [Diagnosing problems in a running JVM](https://balaji1202.github.io/java.info/diagnosing.html) shows how to take one; start production JVMs with `-XX:+HeapDumpOnOutOfMemoryError` so the dump exists when you need it.

```warn header="LinkedHashMap is not a production cache"
The bounded `LinkedHashMap` fixes the leak in this single-threaded program. It isn't thread-safe, and wrapping it in `Collections.synchronizedMap` puts every request behind one lock. In a server, use a real cache with a size limit, such as Caffeine, covered in [Caching for performance](info:caching-performance).
```

The heap ceiling isn't the only ceiling. In a container, the process can be killed by the kernel before the JVM ever throws `OutOfMemoryError`; [Garbage collection](info:garbage-collection) shows the difference.

## Summary

- Allocating is a few nanoseconds; the cost is paid later as collector CPU and cache misses. Watch **bytes per request**, not allocation time.
- Measure bytes per call with `ThreadMXBean.getThreadAllocatedBytes` (or JMH's `-prof gc`, `gc.alloc.rate.norm`), and find allocators in a running service with JFR's `allocation-by-site`.
- The usual sources: `+=` in loops, `String.format` in hot code, boxed values in collections, collections grown from empty.
- Escape analysis can remove allocations of objects that never leave a method; you can't see it in the source, so measure.
- Reuse large buffers only after a measurement, always clear them, test the clearing, and remember that `ThreadLocal` buys nothing with virtual threads.
- A leak is a reachable object that should be gone. Look for the live heap after GC rising, compare two class histograms, then find the holder with a heap dump.
