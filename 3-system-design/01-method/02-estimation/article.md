# Back-of-the-envelope estimation

Sorting 1,000 rows in memory is instant; sorting a billion needs a plan. You can tell the difference without measuring, and that instinct, with units attached, is estimation: requests per second, bytes, milliseconds.

The goal isn't precision. It's finding out **which order of magnitude you're in**, because that decides the architecture. 50 writes per second and 50,000 writes per second are different systems; 48 and 52 are the same system.

## Conversions to know by heart

**Time**

- A day has 86,400 seconds. Round to **10⁵** for mental math.
- A month is about **2.6 million** seconds, a year about **31.5 million**.
- So **1 million per day ≈ 12 per second**, and **100 million per day ≈ 1,200 per second**.

**Size**

- 1 KB = 10³ bytes, 1 MB = 10⁶, 1 GB = 10⁹, 1 TB = 10¹², 1 PB = 10¹⁵.
- 2¹⁰ ≈ a thousand, 2²⁰ ≈ a million, 2³⁰ ≈ a billion, 2⁴⁰ ≈ a trillion.
- An ASCII character is 1 byte; in UTF-8 a character is 1 to 4 bytes.
- Network speeds are in **bits**: 1 Gbit/s is 125 MB/s.

**Peak vs. average**

Traffic follows the day: a quiet night, a busy evening, spikes when something happens. Plan for **peak = 3 to 10 times the average**, and say which factor you chose.

## Anchors: how fast things are

You also need a feel for how long operations take and how much one machine can do. [Latency numbers](info:latency-numbers) in the reference section has the full table; here are the ratios to keep in your head:

| Operation | Order of magnitude (typical) |
|---|---|
| Read from memory | ~100 ns |
| Random read from an SSD | ~100 µs (1,000x memory) |
| Round trip inside a data center | ~0.5 ms |
| Lookup of one row by primary key, data in memory, inside the database | ~0.1 ms (add the round trip) |
| Round trip between continents | 70 to 150 ms (light in fiber; no tuning fixes it) |

And capacity, as rough rules of thumb:

- A simple HTTP handler on one core: **thousands to tens of thousands** of requests per second.
- One Redis instance: on the order of **100,000** simple operations per second.
- One Postgres primary: **thousands** of small write transactions per second without heroics; far more reads with replicas and caches. Its limits arrive well before "internet scale".

These are starting points for an estimate, not facts about your system. The only number you can trust for a specific service is one you measured with a load test ([Load testing](info:load-testing)).

```warn header="Don't quote anchors as measurements"
"Postgres does 10,000 writes per second" is false or true depending on row size, indexes, `fsync` settings, hardware and batching. In a design, say "I'll assume a few thousand writes per second per primary, to be confirmed by a load test". That's honest, and it's how real capacity plans start.
```

## The template

For any design, fill in these lines:

```text
Users:               DAU (often 10-50% of monthly users) x actions per user per day
Average rate:        daily actions / 86,400
Peak rate:           average x 3..10
Read:write ratio:    state it (100:1 shortener, ~1:1 chat, 10:1 feed)
Record size:         bytes per record, x2 for indexes and overhead
Storage:             records per day x size x days kept, x3 for replicas
Bandwidth:           peak rate x response size
Cache:               working set (the hot 20% that serves 80% of reads) x size
Servers:             peak rate / rate per server (measured) + spare for failures
```

Every line should end in a **conclusion**: a sentence that confirms or rules out a design option.

## A worked example: a URL shortener

Assumptions, stated out loud: 100 million new short links per month; 100 reads per write; about 500 bytes per record; links kept for 5 years.

**Writes.** 100,000,000 / 2,600,000 s ≈ **40 per second** on average. With a peak factor of 5, about **200 per second**.

**Reads.** 100 times the writes: **4,000 per second** on average, **20,000 per second** at peak.

**Storage.** 100 million × 60 months = 6 billion records. × 500 bytes = **3 TB**. With 3 replicas, about **9 TB**.

**Bandwidth.** 20,000 per second × 500 bytes = **10 MB/s**. Trivial.

**Cache.** Say 100 million links are active in a day and 20% of them get 80% of the clicks. Caching 20 million entries × 100 bytes (code plus URL) is **2 GB**: one Redis node.

**Conclusion.** Reads at 20,000 per second are well within one cache node and a few database replicas. Writes at 200 per second are tiny. The real concerns are **storage (3 TB, growing)** and **availability of the redirect path**, not throughput. That steers the design discussion toward the key space, caching and replication, and away from heroic scaling. [A URL shortener](info:url-shortener) takes it from there.

## Three more shapes

Different products land in very different places. Quick estimates for three, each with its conclusion:

**Chat, 50 million daily users, 40 messages each.** 2 billion messages a day ≈ **23,000 per second**, maybe 100,000 at peak. At 500 bytes stored per message, **1 TB a day**. If 20% of users are connected at peak, that's **10 million open connections**. Conclusion: connections and storage growth drive the design, not request rate. ([Chat](info:chat).)

**Photo sharing, 10 million uploads a day at 2 MB.** ~120 uploads per second, but **20 TB a day** of bytes, 7 PB a year. Conclusion: photo bytes go to an object store behind a CDN; the database only holds metadata.

**Metrics, 5,000 servers × 200 series every 10 seconds.** **100,000 samples per second.** At about 1.5 bytes per sample after compression, ~13 GB a day. Conclusion: a single time-series store can take the write rate; the risk is the number of distinct series, not bytes. ([A metrics pipeline](info:metrics-pipeline).)

## Little's law: how many in flight?

One more tool comes up constantly. **Little's law** says the average number of requests in a system equals the arrival rate times the average time each spends inside:

```text
L = λ × W
in flight = rate × time per request
```

A crawler fetching 1,650 pages per second, each taking 0.5 s, has 1,650 × 0.5 ≈ **825 fetches in flight** at any moment. A service handling 2,000 requests per second at 50 ms each holds about 100 requests at once, which tells you how many threads, connections or database connections it needs. [Latency, throughput and queueing](info:latency-throughput-queueing) shows where it comes from and what happens near saturation.

## Common mistakes

- **Mixing units:** bits vs. bytes, per second vs. per day.
- **Averages instead of peaks.** A system sized for the average falls over every evening.
- **Forgetting replicas and indexes.** Raw record size × count understates disk by 2 to 9 times.
- **False precision.** "38.58 writes per second" pretends to knowledge you don't have. Say "about 40".
- **Numbers without conclusions.** If an estimate didn't change or confirm a decision, it was decoration.
- **Forgetting growth.** Plan for 2 to 10 times today's numbers over the system's life, and say which.

```smart header="Calibrate yourself"
Estimates get better with feedback. Take a service whose dashboards you can see, estimate its request rate, storage and peak from what you know about its users, then compare with the real numbers and note your error factor. After a few rounds, your guesses will be within 2x more often than not.
```

## Summary

- Estimation finds the order of magnitude, which decides the architecture. Round aggressively.
- Know the conversions: 86,400 s a day, 1 million per day ≈ 12 per second, peak = 3 to 10 times average.
- Use anchors for ratios (memory, SSD, network, one server), and confirm any number that matters with a measurement.
- Fill in the template: rates, ratio, size, storage with replicas, bandwidth, cache, servers.
- Use Little's law for concurrency: in flight = rate × time.
- End every estimate with the design decision it supports.
