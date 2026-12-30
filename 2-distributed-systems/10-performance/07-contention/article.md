deep: true

---

# Contention: when threads wait for each other

This is a deep dive: it measures what shared state costs when many threads use it, and builds on the profiling tools from [Profiling with JFR](info:profiling-jfr). You can skip it and continue with [N+1 queries](info:n-plus-one).

A Java server runs request threads truly in parallel, and anything they share (a counter, a map, a configuration object, a pool) becomes a place where they can queue. A lock is a queue with one server: add threads and you add waiting, not throughput. java.info covers the tools: [synchronization](https://balaji1202.github.io/java.info/synchronization.html), [locks](https://balaji1202.github.io/java.info/locks.html), and [concurrent collections](https://balaji1202.github.io/java.info/concurrent-collections.html). This article measures what each one costs under contention.

All numbers below are typical runs on a 10-core laptop with Java 25, measured with a small harness: N platform threads hammer the shared object for one second after a warm-up, three times, and the median is shown. Every run also checked that no update was lost.

## One shared counter, four ways

Every service has counters: requests served, errors, bytes sent. Here are four ways to share one:

```java
static class Synchronized implements Counter {
    private long value;
    public synchronized void increment() { value++; }
    public synchronized long get() { return value; }
}
static class Locked implements Counter {
    private final ReentrantLock lock = new ReentrantLock();
    private long value;
    public void increment() { lock.lock(); try { value++; } finally { lock.unlock(); } }
    public long get() { lock.lock(); try { return value; } finally { lock.unlock(); } }
}
static class Atomic implements Counter {
    private final AtomicLong value = new AtomicLong();
    public void increment() { value.incrementAndGet(); }
    public long get() { return value.get(); }
}
static class Adder implements Counter {
    private final LongAdder value = new LongAdder();
    public void increment() { value.increment(); }
    public long get() { return value.sum(); }
}
```

Total increments per microsecond, all threads together (two full runs gave the same picture; the second run's numbers are within about 10% except where noted):

```
                  1 thr    2 thr    4 thr    8 thr
synchronized      314.9     37.1     29.8     32.4
ReentrantLock     308.9     22.8    183.1    174.1
AtomicLong        553.0    102.7     76.6     22.6
LongAdder         263.5    511.1    911.9   1518.8
```

Read it row by row:

- **One thread:** `AtomicLong` is fastest, and `LongAdder` is the slowest. Without contention, the simplest design wins.
- **Two threads:** every design built on **one shared variable** gets *slower in total*, not just per thread. `AtomicLong` drops from 553 to 103, `synchronized` from 315 to 37. Two cores now fight over one memory location: each increment has to pull the cache line holding the value from the other core's cache. Adding the second core cost 80–90% of the throughput.
- **More threads:** `AtomicLong` keeps falling (23 at 8 threads, 32 in the second run). The locks stay low. `LongAdder` is the only design whose throughput **grows** with threads, to about 1,500 at 8: 67 times `AtomicLong`.

`LongAdder` avoids the shared variable. When it detects contention, it spreads increments over several cells, roughly one per contending thread, and `sum()` adds them up when you read. Writes stop colliding. The price: `sum()` is not an atomic snapshot (increments that happen during the sum may or may not be included). That's fine for metrics; it's wrong for "give me the next unique id", which needs `AtomicLong`.

One cell needs an honest note. `ReentrantLock` was much faster with 4 and 8 threads than with 2, in both runs. A likely explanation is that the lock is not fair by default: a thread that releases it can immediately take it again, so with many threads parked and waiting, the running thread often keeps the lock for many increments in a row without a handoff. That's a guess I didn't verify, and it isn't a reason to choose a lock for a counter; the reliable conclusion is the direction: one shared variable gets slower as threads are added, and a striped design gets faster.

## Read-mostly data: don't make readers write

A configuration object is read on every request and changed rarely. Two ways to share it, measured with one writer updating it every 100 ms:

```java
record Config(int limit, Map<String, String> flags) {}       // immutable snapshot

static class ReadWriteLocked implements Holder {
    private final ReentrantReadWriteLock rw = new ReentrantReadWriteLock();
    private int limit = 100;
    private final Map<String, String> flags = new HashMap<>(Map.of("search", "on"));
    public int readLimit() {
        rw.readLock().lock();
        try { return flags.containsKey("search") ? limit : 0; } finally { rw.readLock().unlock(); }
    }
    public void update(int l) {
        rw.writeLock().lock();
        try { limit = l; flags.put("search", "on"); } finally { rw.writeLock().unlock(); }
    }
}

static class VolatileSnapshot implements Holder {
    private volatile Config current = new Config(100, Map.of("search", "on"));
    public int readLimit() {
        Config c = current;                                   // one volatile read, no writes
        return c.flags().containsKey("search") ? c.limit() : 0;
    }
    public synchronized void update(int l) {                 // writers serialized among themselves
        current = new Config(l, Map.of("search", "on"));     // build a new snapshot, then publish it
    }
}
```

```
                      1 thr    2 thr    4 thr    8 thr   (reads per microsecond)
read-write lock       142.0     13.7      6.9      2.6
volatile snapshot    2125.1   4202.0   7620.1  10686.5
```

At 8 threads, the snapshot is **4,000 times** faster, and it scales with threads while the read-write lock collapses. The reason is in what a reader *writes*. Taking a read lock increments a shared reader count, a write to one memory location by every reader on every request: the same collision as the shared counter. Reading a `volatile` field writes nothing, so readers on different cores never disturb each other.

The pattern is **copy-on-write**: the writer builds a complete new object and publishes it with one assignment; each reader uses whichever snapshot it read, start to finish. It's correct only if the snapshot is **immutable** (a record with unmodifiable collections, as here) and if writers don't race each other (here, `synchronized` on `update`, which is fine because writes are rare).

## Do less while holding the lock

Most real contention isn't a counter; it's a lock around a section that does real work. This recorder counts events by key, and each event first costs some CPU (20 SHA-256 hashes, standing in for parsing and validation). Three designs, in a program that runs one of them on N threads for a few seconds and checks that no event was lost:

```java
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.LongAdder;

// Events per second for three ways of sharing a map of counts.
// Usage: java -cp out Recorder wide|narrow|concurrent <threads> <seconds>
public class Recorder {
    static final int KEYS = 1_000;

    interface Sink {
        void record(int key, byte[] payload) throws Exception;
        long total();
    }

    // Some CPU per event, standing in for parsing and validation: 20 SHA-256 hashes.
    static int work(byte[] payload) throws Exception {
        var md = MessageDigest.getInstance("SHA-256");
        byte[] h = payload;
        for (int i = 0; i < 20; i++) h = md.digest(h);
        return h[0];
    }

    static class Wide implements Sink {                          // the work happens inside the lock
        private final Map<Integer, Long> counts = new HashMap<>();
        public synchronized void record(int key, byte[] payload) throws Exception {
            int bucket = Math.floorMod(key + work(payload), KEYS);
            counts.merge(bucket, 1L, Long::sum);
        }
        public synchronized long total() { return counts.values().stream().mapToLong(Long::longValue).sum(); }
    }

    static class Narrow implements Sink {                        // work first, lock only around the update
        private final Map<Integer, Long> counts = new HashMap<>();
        public void record(int key, byte[] payload) throws Exception {
            int bucket = Math.floorMod(key + work(payload), KEYS);
            synchronized (this) { counts.merge(bucket, 1L, Long::sum); }
        }
        public synchronized long total() { return counts.values().stream().mapToLong(Long::longValue).sum(); }
    }

    static class Concurrent implements Sink {                    // no explicit lock at all
        private final ConcurrentHashMap<Integer, LongAdder> counts = new ConcurrentHashMap<>();
        public void record(int key, byte[] payload) throws Exception {
            int bucket = Math.floorMod(key + work(payload), KEYS);
            counts.computeIfAbsent(bucket, k -> new LongAdder()).increment();
        }
        public long total() { return counts.values().stream().mapToLong(LongAdder::sum).sum(); }
    }

    public static void main(String[] args) throws Exception {
        Sink sink = switch (args[0]) {
            case "wide" -> new Wide();
            case "narrow" -> new Narrow();
            default -> new Concurrent();
        };
        int threads = Integer.parseInt(args[1]);
        long end = System.nanoTime() + Long.parseLong(args[2]) * 1_000_000_000L;
        var sent = new LongAdder();
        var start = new CountDownLatch(1);
        var futures = new ArrayList<Future<?>>();
        try (var pool = Executors.newFixedThreadPool(threads)) {
            for (int t = 0; t < threads; t++) {
                futures.add(pool.submit(() -> {
                    start.await();                               // all threads start together
                    var rnd = ThreadLocalRandom.current();
                    byte[] payload = new byte[64];
                    while (System.nanoTime() < end) {
                        rnd.nextBytes(payload);
                        sink.record(rnd.nextInt(KEYS), payload);
                        sent.increment();
                    }
                    return null;
                }));
            }
            start.countDown();
        }
        for (var f : futures) f.get();                           // rethrows any failure
        System.out.printf("%s, %d threads: %.2fM events/s, every event recorded: %b%n", args[0], threads,
            sent.sum() / Double.parseDouble(args[2]) / 1e6, sink.total() == sent.sum());
    }
}
```

Compile it with `javac -d out Recorder.java` and run each design with 1, 2, 4, and 8 threads, for example `java -cp out Recorder narrow 4 3`.

Events per second, two runs of 3 seconds each (every run recorded every event):

| Threads | wide | narrow | `ConcurrentHashMap` |
|---|---|---|---|
| 1 | 1.52M, 1.46M | 1.52M, 1.53M | 1.50M, 1.47M |
| 2 | 0.94M, 0.92M | 2.73M, 2.59M | 2.78M, 2.77M |
| 4 | 1.00M, 0.98M | 4.69M, 4.66M | 4.63M, 4.34M |
| 8 | 0.92M, 0.99M | 3.62M, 3.38M | 7.10M, 6.96M |

- **Wide** never gets faster than one thread. With the hashing inside the lock, only one thread works at a time, and the others queue; the handoffs make it slower than a single thread.
- **Narrow** scales until 4 threads, then falls back: the lock is held only for a map update, but at 8 threads those updates arrive fast enough to queue again.
- **`ConcurrentHashMap` with `LongAdder`** keeps scaling: it locks per bin internally, and `LongAdder` spreads the increments.

Contention is roughly *the number of threads competing* times *the time each spends inside the critical section*. You rarely control the first. The cheap fix is the second: move everything that doesn't need the lock (computing, parsing, I/O) out of it.

## Finding the lock

Run the wide recorder with 8 threads under JFR, and the CPU profile points the wrong way: `jfr view hot-methods` shows SHA-256 internals at the top, because that's what the one running thread does. The clue is the **sample count**: 480 execution samples in 5 seconds for 8 threads, where 8 busy threads would give about 4,000. Seven threads were not running. The view that names the lock is `contention-by-site`:

```
$ jfr view contention-by-site wide.jfr

StackTrace                                                Count    Avg.    Max.
--------------------------------------------------------- ----- ------- -------
Recorder$Wide.record(int, byte[])                            29 14.0 ms 25.8 ms
```

It found the right method, but only 29 events in 5 seconds. JFR records a `jdk.JavaMonitorEnter` event only when a thread waits longer than a threshold: 20 ms with `settings=default`, 10 ms with `settings=profile`. Most waits here were shorter. Lowering the threshold for a lab run shows the real picture:

```
$ java -XX:StartFlightRecording:filename=wide-low.jfr,settings=profile,+jdk.JavaMonitorEnter#threshold=0ms \
       -cp out Recorder wide 8 5
$ jfr view contention-by-site wide-low.jfr

StackTrace                                            Count      Avg.      Max.
---------------------------------------------------- ------ --------- ---------
Recorder$Wide.record(int, byte[])                    66,311  0.526 ms   23.2 ms
```

66,311 waits in 5 seconds, half a millisecond each. So: **no contention events doesn't mean no contention**, only no waits above the threshold. In production, keep the default threshold (recording every short wait is expensive) and treat a low sample count, or throughput that doesn't grow with threads, as the signal to look closer. `ReentrantLock` waits aren't monitor waits: they appear as `jdk.ThreadPark` events, which `jfr view jdk.ThreadPark <file>` lists.

## False sharing

Two threads that never touch the same variable can still collide, if their variables sit in the same **cache line**, the unit (64 bytes on most CPUs) that cores move between their caches. Each write by one core invalidates the line in the other core's cache, even though the other core only cares about the neighboring 8 bytes.

This program has two threads each incrementing their own slot in one `long[]`, with `volatile` writes (as for any field other threads read), and only changes the distance between the slots:

```java
static void increment(long[] slots, int i) {
    SLOT.setVolatile(slots, i, (long) SLOT.getVolatile(slots, i) + 1);    // SLOT: a VarHandle for long[]
}
```

```
slots   8 bytes apart: median    460 ms (min 159, max 461)
slots  64 bytes apart: median    159 ms (min 159, max 159)
slots 128 bytes apart: median    159 ms (min 159, max 159)
slots 256 bytes apart: median    159 ms (min 159, max 159)
```

Adjacent slots: **2.9 times slower**, for the same work with no shared variable. (The 159 ms minimum in the first row is a run where the two threads happened not to overlap.) An earlier version of this program, with plain `++` instead of volatile access, showed nothing at all: the JIT kept each counter in a register and wrote it once at the end. False sharing matters for data that's genuinely shared, written often, and laid out next to other hot data. It's rare in application code; `LongAdder` already pads its cells to avoid it. Remember it when a design has per-thread slots in one array.

## Virtual threads and locks

With [virtual threads](https://balaji1202.github.io/java.info/virtual-threads.html), thousands of requests run on a few carrier threads. Before Java 24, a virtual thread that blocked inside `synchronized` was **pinned** to its carrier, and enough pinned threads could stall the whole server. Since Java 24, `synchronized` no longer pins in that case. Pinning still happens in a few situations, such as blocking inside native code, and JFR's `jdk.VirtualThreadPinned` event records each occurrence with a stack trace.

The bigger issue with virtual threads is the one this whole article is about: a server that used to have 200 threads competing for a lock may now have 10,000. A lock that was rarely contended can become the bottleneck. And never hold a lock while doing I/O or calling code you don't control: the time inside the critical section becomes the time of the slowest remote call.

## Summary

- A lock is a queue. Shared state turns parallel threads into a line; adding threads adds waiting.
- One shared variable (`AtomicLong`, `synchronized`) got slower in total as threads were added: from 553 to 23 increments per microsecond for `AtomicLong` at 8 threads. `LongAdder` grew to 1,500; use it for counters and metrics, not for unique ids.
- For read-mostly data, publish immutable snapshots through a `volatile` field: 4,000 times the read-write lock's throughput at 8 threads, because readers write nothing.
- Keep work out of critical sections; the wide lock never beat one thread, the narrow one scaled to 4, `ConcurrentHashMap` with `LongAdder` to 8.
- Find locks with `jfr view contention-by-site`, knowing it only records waits above a threshold, and with the CPU profile's sample count.
- False sharing is real (2.9 times here), but only for hot, genuinely shared data in the same cache line.
- Test concurrent code for correctness under load first: a race isn't slow, it's wrong.
