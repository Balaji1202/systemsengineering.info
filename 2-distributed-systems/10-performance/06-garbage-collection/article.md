deep: true

---

# Garbage collection: the cost is CPU, not pauses

This is a deep dive: it builds on [Allocation](info:allocation) and measures what the JVM's collectors cost a service in a container. You can skip it and continue with [N+1 queries](info:n-plus-one).

When a Java service is slow, people often blame garbage collection pauses, look for long ones, and find none. Modern collectors keep pauses to around a millisecond, so the cost hides somewhere else: **CPU** taken from your request threads, **memory** the collector needs as headroom, and the **container limit** the whole process has to fit under. java.info's [Garbage collection](https://balaji1202.github.io/java.info/garbage-collection.html) explains reachability; this article measures.

## What the collector does

The JVM's collectors are **generational**. New objects go into the **young generation**. When it fills, a **young collection** copies the objects that are still alive to a survivor space or, after surviving a few times, to the **old generation**, and reclaims everything else at once. Most objects die young, so a young collection is quick: its cost grows with what survives, not with the garbage.

The old generation is the expensive part. Finding out which old objects are still alive means **marking**: following every reference from the roots through the whole live graph. The collectors differ mainly in how and when they do that:

| Collector | How it works | Built for |
|---|---|---|
| Serial (`-XX:+UseSerialGC`) | one thread, stops the application | small heaps, one CPU |
| Parallel (`-XX:+UseParallelGC`) | many threads, stops the application | batch throughput |
| G1 (`-XX:+UseG1GC`, the default) | young collections stop the application; marks the old generation concurrently, then cleans it up in small pauses | a balance of throughput and pause time |
| ZGC (`-XX:+UseZGC`) | does almost everything concurrently, pauses well under a millisecond, generational since Java 23 | large heaps with tight latency targets |

Shenandoah, another concurrent collector, ships in most OpenJDK builds as well. "Concurrent" means the collector works while your threads run, so it doesn't stop them for long, but it still needs CPU, and it gets it from the same cores your requests use.

## The experiment

The unfixed search service from [Profiling with JFR](info:profiling-jfr) is a good subject: it allocates about 8 MB per request, almost all of which dies immediately. Many real services also keep a large **live set**: an in-process cache, session data, loaded reference data. To add one, this wrapper builds about 400 MB of small linked objects before starting the server and keeps them for the whole run:

```java
import java.util.*;

// Starts the Search service with a live heap of small, linked objects kept for the whole run,
// like a large in-process cache. Usage: java -Dlive=400 GcSearch   (megabytes, roughly)
public class GcSearch {
    record Entry(long key, String value, Entry next) {}
    static final List<Entry> LIVE = new ArrayList<>();

    public static void main(String[] args) throws Exception {
        long liveMb = Long.getLong("live", 0);
        long entries = liveMb * 1024 * 1024 / 80;                     // about 80 bytes per entry with its string
        Entry head = null;
        for (long i = 0; i < entries; i++) {
            head = new Entry(i, "v" + i, i % 1000 == 0 ? null : head);  // chains of 1,000
            if (i % 1000 == 999) LIVE.add(head);
        }
        System.gc();
        var rt = Runtime.getRuntime();
        System.out.printf("live heap after GC: %d MB%n", (rt.totalMemory() - rt.freeMemory()) >> 20);
        Search.main(args);
    }
}
```

Each configuration ran in a Docker container limited to 2 CPUs and 1.5 GB, with `-Xmx1g` and the collector under test. The load generator ran in a second container (8 workers, 4 seconds warm-up, 10 seconds measured), so it didn't compete for the service's CPUs. With `Search.java` and `LoadGen.java` from the JFR article in the same folder, one configuration looks like this (the JDK image, not the JRE, because it includes `jcmd`):

```bash
javac -d out Search.java GcSearch.java LoadGen.java
docker network create gc-net
docker run -d --rm --name gc-search --network gc-net --cpus=2 --memory=1.5g \
  -v "$PWD/out":/app eclipse-temurin:25-jdk \
  java -Xmx1g -XX:+UseG1GC -Dlive=400 -Xlog:gc:file=/tmp/gc.log -cp /app GcSearch
docker run --rm --network gc-net -v "$PWD/out":/app eclipse-temurin:25-jdk \
  java -cp /app LoadGen 'http://gc-search:8080/search?q=special' 8 4 10
docker exec gc-search grep -c 'Concurrent Mark Cycle' /tmp/gc.log     # G1's marking cycles so far
docker stop gc-search
```

Change `-XX:+UseG1GC` and `-Dlive=400` for the other rows.

To see the collector's CPU, `jcmd <pid> Thread.print` lists every JVM thread with the CPU time it has used, including the JVM's own threads: `GC Thread#0`, `G1 Conc#0`, `ZWorkerOld#0`, and `VM Thread`, where Serial does its work. Summing those before and after the measured window, and dividing by the process's CPU time over the same window, gives the share spent collecting. (`VM Thread` also does a little non-GC work, so this slightly overstates Serial.) The JVM is process 1 inside the container, so run this with `docker exec gc-search sh -c '...'` around it:

```bash
jcmd 1 Thread.print | grep -E '^"(VM Thread|GC Thread|G1 |Z[A-Z]|Parallel)' \
  | sed 's/.*cpu=\([0-9.]*\)ms.*/\1/' | awk '{s+=$1} END {print s " ms"}'
```

## Results

Two runs of each, on a 10-core laptop shared with other work; differences under about 10% are noise:

| Collector | Live set | Requests/s | GC share of CPU | Old-generation marking |
|---|---|---|---|---|
| Serial | none | 386, 376 | 2% | none |
| Parallel | none | 1,023, 1,002 | under 1% | none |
| G1 | none | 851, 902 | under 1% | 1 cycle (at startup) |
| ZGC | none | 741, 725 | 2% | 17 major collections |
| Serial | 400 MB | 792, 814 | under 1% | none |
| Parallel | 400 MB | 818, 832 | under 1% | none |
| G1 | 400 MB | 653, 652 | **18%, 17%** | **20 cycles**, about 700 ms each |
| ZGC | 400 MB | 707, 710 | **17%, 18%** | 15 major collections |

Three findings, and one of them is a surprise.

**Garbage that dies young is nearly free.** With no live set, every collector spent 2% or less of the CPU on collection, while the handler was producing several gigabytes of garbage per second. The young collections were short (median 0.08–0.25 ms) because almost nothing survived them.

**Heap sizing mattered more than the collector.** Serial with no live set ran at half the speed of everything else. Its GC log showed why:

```
[16.534s][info][gc] GC(6838) Pause Young (Allocation Failure) 11M->4M(23M) 0.084ms
[16.535s][info][gc] GC(6839) Pause Young (Allocation Failure) 11M->4M(23M) 0.073ms
```

The heap stayed at its tiny initial size, 23 MB, and never grew: after each collection most of it was free, so the JVM saw no reason to expand. The young generation was a few megabytes, and the service ran **6,839 collections**, hundreds per second. Each was short, but every one stopped all 8 request threads. With `-Xms1g` (start at the full size) the same configuration served 808 requests per second, with 335 collections. Set `-Xms` equal to `-Xmx` for a server: you're going to use the memory anyway, and you remove a whole class of surprises.

**A large live set made the concurrent collectors work, constantly.** With 400 MB kept alive, G1 and ZGC spent 17–18% of the CPU on collection, and G1's throughput dropped by about a quarter. (ZGC dropped less, from a lower starting point; on 2 CPUs its concurrent threads already cost it throughput with no live set.) The GC log shows G1 marking the old generation again and again:

```
[16.633s][info][gc] GC(334) Pause Remark 447M->447M(677M) 0.421ms
[16.697s][info][gc] GC(334) Pause Cleanup 447M->447M(677M) 0.008ms
[16.698s][info][gc] GC(334) Concurrent Mark Cycle 601.649ms
```

G1 starts a marking cycle when the old generation passes a threshold of the heap (the "initiating heap occupancy"). The 400 MB live set kept it above that threshold permanently, so G1 re-marked millions of unchanged objects back to back: 20 cycles of about 700 ms in the 17 seconds the service ran, almost continuous marking, finding each time that everything was still alive. ZGC ran about as many major collections as without the live set, but each one now had to mark 400 MB. Serial and Parallel never mark the old generation until it fills up, and here nothing new was being promoted, so they paid nothing.

The fix is the same trade as every collector tuning: **memory for CPU**. With the heap doubled (`-Xmx2g`, container 3 GB), G1 ran 2 marking cycles instead of 20, its GC share dropped below 1%, and it served 971 requests per second.

```warn header="Don't conclude that Parallel is best"
This service has an unusual live set: large and never changing. In a typical service, objects keep getting promoted (cached entries replaced, sessions created and expired), the old generation fills, and Parallel and Serial then run a **full collection**: a stop-the-world pause that marks and compacts the whole heap, which takes seconds on a multi-gigabyte heap. G1 and ZGC do that work concurrently precisely to avoid it. What this experiment shows is how to *measure* the trade-off, and that the measurement can surprise you, not which collector to use.
```

```smart header="Why is p99 about 72 ms in every row?"
Every configuration had a p99 between 70 and 76 ms, whatever the collector. That's the container's CPU limit, not GC. `--cpus=2` gives the container 200 ms of CPU per 100 ms period. Eight busy threads use it up in about 25 ms, and then the whole process is **throttled**, frozen, until the next period starts. Requests that arrive during the freeze wait up to 75 ms. With the same container pinned to 2 cores instead (`--cpuset-cpus=0,1`, no quota), G1's p99 fell from 71.8 ms to 20.5 ms. Throttling stretches GC pauses too: a young collection that normally takes 0.25 ms showed up in the log as 64.7 ms when the freeze hit in the middle of it. [cgroups](info:cgroups) explains the mechanism.
```

## Choosing a collector

Start with the default, G1, and change it only when a measurement says so:

- **Latency target in single milliseconds, large heap**: try ZGC. Its pauses don't grow with the heap, but it needs CPU and memory headroom to keep up with allocation.
- **Batch jobs where only total throughput matters**: Parallel. Long pauses don't hurt anyone.
- **Tiny containers (under 2 CPUs or about 2 GB)**: the JVM picks Serial by itself, which is the next section.

Then test the choice with *your* allocation rate and *your* live set, under load, on the CPU and memory limits you'll run with. A collector comparison from a different service tells you very little.

## The limit the process really runs under

The JVM reads the container's memory and CPU limits and sizes itself from them. It also picks the collector: it treats a machine as "server-class" only with at least 2 CPUs and about 2 GB of memory. Asking a JVM what it chose (`java -XX:+PrintFlagsFinal -version`) in different containers:

| Where | Max heap | Collector |
|---|---|---|
| laptop, no limit | 6 GB (a quarter of 24 GB) | G1 |
| container, 2 GB, 2 CPUs | 512 MB (a quarter) | G1 |
| container, 2 GB, 1 CPU | 512 MB | **Serial** |
| container, 256 MB | 126 MB (half: small-memory rule) | **Serial** |
| container, 256 MB, `-XX:MaxRAMPercentage=75` | 192 MB | Serial |

Two surprises for anyone used to a laptop: a 1-CPU container silently runs Serial, and the default heap is a quarter of the container's memory, so a 2 GB container uses 512 MB of heap and wastes the rest.

The heap isn't the whole process, though. The JVM also needs memory for thread stacks, loaded classes (metaspace), JIT-compiled code, GC data structures, and direct buffers. Native memory tracking (`-XX:NativeMemoryTracking=summary`) shows the split; even the tiny `RequestLog` program from [Allocation](info:allocation) had about 28 MB committed outside its heap. A real service with a framework, hundreds of threads, and network buffers uses much more.

Now the leaking `RequestLog` program, in a 256 MB container, with four heap settings. `--memory-swap` set to the same value turns off swap for the container; Docker Desktop otherwise lets a container swap, and the kill comes much later:

```bash
docker run --name oom -m 256m --memory-swap=256m -v "$PWD":/w -w /w \
  eclipse-temurin:25-jdk java -XX:MaxRAMPercentage=90 RequestLog.java leak
docker inspect oom --format '{{.State.ExitCode}} OOMKilled={{.State.OOMKilled}}'
docker rm oom
```

A typical run of each:

```
default heap (126 MB):        OutOfMemoryError after 105,310 requests     exit 0
MaxRAMPercentage=75 (192 MB): OutOfMemoryError after 162,596 requests     exit 0
MaxRAMPercentage=90 (230 MB): killed at about 177 MB of live heap         exit 137, OOMKilled true
-Xmx1g:                       killed at about 157 MB of live heap         exit 137, OOMKilled true
```

The two outcomes are very different failures:

- **Heap below the limit:** the JVM hits its own ceiling first and throws `OutOfMemoryError`. The program can log it, `-XX:+HeapDumpOnOutOfMemoryError` writes a heap dump, and you have a stack trace.
- **Heap at or above the limit:** heap plus everything else passes 256 MB, and the kernel kills the process with `SIGKILL`. Exit code 137 (128 + 9), `OOMKilled` in Docker and Kubernetes, and nothing else: no exception, no log line, no dump.

So set the heap deliberately below the container limit: `-XX:MaxRAMPercentage` of 50–75% is a common starting point, then check the process's actual memory (`docker stats`, the container's memory metric) under load and adjust. A process that's killed by the kernel is much harder to debug than one that throws.

## What to watch

- **GC share of CPU.** Above 5–10%, collection is a real cost. JFR records GC events, and `jfr view gc` and `jfr view gc-pauses` summarize them; thread CPU, as above, gives the share.
- **Live heap after collection**, over hours. A rising floor is a leak ([Allocation](info:allocation)).
- **Allocation rate** and **young collections per second**. Hundreds per second means the young generation is too small or the code allocates too much.
- **Pause distribution**, as a histogram, next to request latency. Pauses that line up with latency spikes are worth chasing; usually they don't.
- **Container memory against the limit**, and restarts with `OOMKilled`.

The order of tuning: allocate less first, then size the heap (`-Xms` equal to `-Xmx`, comfortably under the container limit), and only then change collectors or their settings, measuring each step under load.

## Summary

- The cost of garbage collection is mostly CPU and memory, not pause time. Measure the collector's share of CPU, not only its pauses.
- Short-lived garbage is cheap. A large live set is what makes concurrent collectors (G1, ZGC) work: here they spent 17–18% of the CPU re-marking 400 MB that never changed.
- Collector tuning trades memory for CPU: doubling G1's heap cut its marking cycles from 20 to 2 and its GC share below 1%.
- Heap sizing can matter more than the collector: a heap stuck at its initial 23 MB halved throughput; `-Xms` fixed it.
- The JVM sizes itself from the container: a quarter of the memory as heap, and Serial below 2 CPUs or about 2 GB.
- Keep the heap below the container limit with room for non-heap memory, or the kernel kills the process (exit 137) with no exception and no dump.
- CPU quotas throttle the whole process and can dominate p99; don't blame the collector before checking.
