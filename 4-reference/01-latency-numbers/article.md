# Latency numbers and capacity anchors

[Estimation](info:estimation) needs a few numbers you carry in your head: how long a memory read takes compared with a disk read or a trip across the ocean, how many requests a server or a database handles, how many seconds are in a day. This page collects them.

Every number here is **approximate**. Hardware varies, clouds vary, and the same operation can differ by ten times between two machines. What stays stable is the **order of magnitude** and the **ratios**: memory is about a thousand times faster than an SSD read, which is a thousand times faster than a round trip between continents. Use the numbers to choose between designs, then measure the one you chose.

## Where the classic list comes from

The well-known "latency numbers every programmer should know" list goes back to Jeff Dean's talks at Google around 2009 and to a table in Peter Norvig's essay "Teach Yourself Programming in Ten Years". It has been copied, updated and extrapolated many times since. Some entries have barely changed in fifteen years (a memory reference, a disk seek, the speed of light); others changed a lot (SSDs replaced disks for most work, and data-center networks got about ten times faster).

The table below updates the list to typical server hardware of the mid-2020s: NVMe SSDs, 10 to 100 Gbit/s networks, cloud regions with several availability zones. The ranges come from the sources at the end of this page and from measurements in this tutorial. Treat each one as "typically within this range", not as a specification.

## Latency

| Operation | Approximate time | Notes |
|---|---|---|
| L1 cache reference | ~1 ns | A few CPU cycles |
| Branch mispredict | ~3–5 ns | |
| L2 cache reference | ~3–5 ns | |
| L3 cache reference | ~10–20 ns | Shared by the cores of a socket |
| Uncontended lock and unlock | ~15–25 ns | Contended locks are far slower |
| Main memory reference | ~80–120 ns | About 100 times an L1 hit |
| Compress 1 KB with a fast compressor (LZ4, Snappy) | ~1–2 µs | |
| Send 1 KB over a 10 Gbit/s link | ~1 µs | Serialization time only, no round trip |
| Read 1 MB sequentially from memory | ~20–100 µs | Single thread; tens of GB/s |
| Random 4 KB read from an NVMe SSD | ~20–100 µs | Lower per read with many reads in parallel |
| Round trip within one availability zone | ~0.1–0.5 ms | Cloud networks; a bare-metal rack can be lower |
| Read 1 MB sequentially from an NVMe SSD | ~0.1–0.3 ms | 3–14 GB/s depending on generation |
| Small write plus fsync | ~0.02 ms to several ms | Server SSDs with power-loss protection are fast; laptops and consumer drives are slow |
| Round trip between zones in one region | ~0.5–2 ms | |
| Read 1 MB from a cloud network disk | ~1–10 ms | Depends on provisioned throughput |
| Read 1 MB over a 1 Gbit/s link | ~8 ms | ~1 ms at 10 Gbit/s |
| Hard disk seek | ~5–10 ms | Rare in new systems, common in archives |
| Read 1 MB sequentially from a hard disk | ~5 ms | ~200 MB/s |
| Round trip US East ↔ US West | ~60–80 ms | |
| Round trip US East ↔ Western Europe | ~70–90 ms | |
| Round trip Europe ↔ East Asia, or US ↔ Australia | ~150–250 ms | |
| New TCP connection with TLS 1.3 | 2 round trips | Before the first byte of the request ([DNS, TCP and TLS](info:dns-tcp-tls)) |

To feel the ratios, scale them up: if an L1 cache hit took **one second**, a memory reference would take about **one and a half minutes**, an SSD read about **a day**, a round trip inside a zone **a few days**, and a round trip to the other side of the world **about six years**.

## Physics of distance

Light in optical fiber travels at about 200,000 km/s, two thirds of its speed in a vacuum. That's **1 ms of round trip per 100 km of fiber**. New York to London is about 5,600 km in a straight line, so at least 56 ms round trip; real routes are longer and add switching, so about 70 ms is typical. No engineering removes this: if your users are on another continent, either the data moves closer to them (a CDN, a regional replica), or every round trip costs tens of milliseconds. A design with five sequential cross-ocean round trips per request has a latency floor of about half a second.

## What the numbers say

- **Memory is roughly 1,000 times faster than an SSD read, which is roughly 1,000 times faster than an intercontinental round trip.** Caching wins by skipping the slower tier.
- **Sequential beats random** on every device. That's why databases write logs and read pages ([crash safety](info:crash-safety), [storage engines](info:storage-engines)).
- **Round trips dominate.** Inside a data center, the network round trip (0.1–0.5 ms) is larger than the work of a simple key lookup (microseconds). A request that makes 50 sequential database calls spends most of its time waiting ([N+1 queries](info:n-plus-one)).
- **fsync is the expensive part of a durable write.** Grouping many writes into one fsync (group commit) is the main trick behind write throughput.
- **Averages hide tails.** Every number above has a slow tail: a garbage collection pause, a busy neighbor, a retransmitted packet. Design with percentiles ([scalability and percentiles](info:scalability-percentiles), [tail latency](info:tail-latency)).

## Throughput anchors

How much one thing does per second, for sizing:

| Component | Typical throughput | Notes |
|---|---|---|
| Memory bandwidth, one core | ~10–30 GB/s | A whole server: hundreds of GB/s |
| NVMe SSD, sequential | ~3–14 GB/s | PCIe 4.0 up to ~7, PCIe 5.0 up to ~14 |
| NVMe SSD, random 4 KB reads | ~100,000 to over 1,000,000 IOPS | Needs many reads in flight |
| Cloud network disk | ~3,000 to tens of thousands of IOPS | Provisioned; check your provider's current limits |
| Data-center network link | 10–100 Gbit/s (1.25–12.5 GB/s) | Per server |
| A simple HTTP handler | thousands to tens of thousands of req/s per core | Depends on payload and framework; measure ([load testing](info:load-testing)) |
| Postgres, simple indexed reads | ~20,000 queries/s on one core | pgbench read-only, 8 clients, on a small machine |
| Postgres, durable writes | thousands to tens of thousands of commits/s per primary | Limited by fsync and group commit |
| Redis, simple commands | ~100,000+ ops/s per instance | Commands run on one thread; pipelining goes much higher |
| Kafka partition | tens of MB/s | A broker: hundreds of MB/s ([partitions and keys](info:partitions-keys)) |
| HNSW vector search | ~1 ms per query at 50,000 vectors | Exact scan of the same set: ~28 ms, on one small machine |

A single well-tuned server handles thousands of simple requests per second, and a single Postgres primary thousands of writes per second. Most systems never outgrow that; when yours will, [capacity planning](info:capacity-planning) shows how to find out ahead of time.

## Estimation anchors

| Quantity | Value |
|---|---|
| Seconds in a day | 86,400 (round to 10⁵) |
| Seconds in a month | ~2.6 million |
| Seconds in a year | ~31.5 million |
| 1 million requests per day | ~12 per second |
| 100 million requests per day | ~1,150 per second |
| Peak versus average | 3× to 10× |
| Daily active users | often 10–50% of monthly active users |
| Storage overhead | ×2 for indexes and metadata, ×3 for replication |
| 2¹⁰, 2²⁰, 2³⁰, 2⁴⁰ | ~1 thousand, ~1 million, ~1 billion, ~1 trillion |
| 1 character | 1 byte in ASCII, 1–4 bytes in UTF-8 |
| Little's law | items in the system = arrival rate × time in the system ([latency, throughput and queueing](info:latency-throughput-queueing)) |

## AI anchors

These change fastest, so they're dated: **approximate, as of December 2026**. Check your provider's documentation and measure.

| Quantity | Rough value |
|---|---|
| Tokens per English word | ~1.3 (a token is ~4 characters of English); other languages and code use more |
| A page of prose | ~500 words, ~650 tokens |
| Time to first token | a few hundred ms to a few seconds; longer when the model thinks first |
| Output speed | tens to a couple of hundred tokens per second per stream |
| Embedding a short text | milliseconds to tens of milliseconds per API call; batch many texts per call |
| One 1,024-dimension float32 embedding | 4 KB (2 KB as half precision) |

Prices and context window sizes change too often to list here. aiengineering.info's [choosing a model](https://balaji1202.github.io/aiengineering.info/choosing-a-model.html) lists them with a date, and [latency](https://balaji1202.github.io/aiengineering.info/latency.html) explains what a model call's time is made of.

## Measure your own

The numbers that matter most come from your own machines. This program measures three of them with the JDK alone:

```java
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Random;
import static java.nio.file.StandardOpenOption.*;

public class Anchors {

    public static void main(String[] args) throws IOException {
        // 1. Random lookups in a HashMap too big for the CPU caches.
        var map = new HashMap<Integer, Integer>();
        for (int i = 0; i < 5_000_000; i++) map.put(i, i);
        var random = new Random(1);
        long sum = 0, start = System.nanoTime();
        for (int i = 0; i < 5_000_000; i++) sum += map.get(random.nextInt(5_000_000));
        report("HashMap get, 5M entries, random key", System.nanoTime() - start, 5_000_000);

        // 2. Read 1 MB sequentially from memory (a long[] of 128K elements).
        long[] data = new long[1 << 17];
        for (int i = 0; i < data.length; i++) data[i] = i;
        start = System.nanoTime();
        for (int round = 0; round < 1_000; round++)
            for (long v : data) sum += v;
        report("read 1 MB sequentially from memory", System.nanoTime() - start, 1_000);

        // 3. Write 4 KB and force it to disk, 200 times.
        Path file = Files.createTempFile("anchors", ".dat");
        try (var channel = FileChannel.open(file, WRITE)) {
            var block = ByteBuffer.allocate(4096);
            start = System.nanoTime();
            for (int i = 0; i < 200; i++) {
                block.clear();
                channel.write(block);
                channel.force(false);                          // fsync
            }
            report("write 4 KB + fsync", System.nanoTime() - start, 200);
        } finally {
            Files.delete(file);
        }
        System.out.println("(ignore: " + sum % 10 + ")");
    }

    static void report(String what, long nanos, int count) {
        double each = (double) nanos / count;
        String text = each < 1_000 ? "%.0f ns".formatted(each)
                : each < 1_000_000 ? "%.1f µs".formatted(each / 1_000)
                : "%.2f ms".formatted(each / 1_000_000);
        System.out.printf("%-40s %s%n", what, text);
    }
}
```

A typical run with `java Anchors.java` on a laptop (Apple M5, macOS):

```
HashMap get, 5M entries, random key      42 ns
read 1 MB sequentially from memory       45.9 µs
write 4 KB + fsync                       3.90 ms
(ignore: 8)
```

The memory numbers sit inside the table's ranges. The fsync is at the slow end, as consumer drives usually are. (On macOS, a plain `fsync` doesn't wait for the drive's own cache; that takes `F_FULLFSYNC`, and whether `FileChannel.force` uses it depends on the JDK build, so Mac results vary widely.) The same program on a Linux server with an enterprise NVMe drive often reports tens of microseconds, around a hundred times faster. That gap is exactly why you measure instead of quoting a table. (This is a rough benchmark; for small operations, use JMH, as in [measured optimization](info:measured-optimisation).)

## Sources

- Jeff Dean, "Designs, Lessons and Advice from Building Large Distributed Systems" (LADIS keynote, 2009), the origin of the popular list.
- Peter Norvig, "Teach Yourself Programming in Ten Years", whose table of timings came earlier.
- Colin Scott, "Latency Numbers Every Programmer Should Know", an interactive page that extrapolates the list by year. The extrapolations are estimates, not measurements.
- Simon Eskildsen, "napkin-math", a GitHub repository with measured benchmarks and estimation exercises.
- Brendan Gregg, *Systems Performance*, 2nd edition (2020), for latency scales and how to measure them.
- Your cloud provider's documentation, for zone-to-zone latency and disk limits, which change over time.

[Further reading](info:further-reading) has more on each.

## Summary

- Use these numbers for orders of magnitude and ratios, not exact values; measure your own.
- Memory, SSD and the network are each roughly a thousand times apart: ~100 ns, ~100 µs, ~100 ms across an ocean.
- Light in fiber costs about 1 ms of round trip per 100 km; distance is a floor no design removes.
- Sequential beats random, batching beats an fsync per write, and round trips usually cost more than the work.
- One server handles thousands of simple requests per second, one Postgres primary thousands of writes per second, one Redis instance around a hundred thousand simple operations per second.
- For estimation: 86,400 seconds in a day, 1 million per day ≈ 12 per second, peaks 3 to 10 times average.
- AI numbers change fastest: date them, and check the provider's current documentation.
