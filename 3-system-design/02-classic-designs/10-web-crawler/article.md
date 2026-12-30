deep: true

---

# A web crawler

This is a deep dive: it applies the method from [The design conversation](info:design-conversation) to a crawler, and introduces the Bloom filter along the way. You can skip it and continue with [A metrics and logging pipeline](info:metrics-pipeline).

A browser fetches pages for one person. A crawler fetches **billions** of them, for a search index, an archive, or the document store behind a retrieval system. It must stay polite to every site it visits, avoid fetching the same page twice, escape pages designed to trap it, and keep going while a good fraction of the web times out, lies about its content type or serves gigabytes of garbage.

Fetching one page uses what you've already seen: DNS, TCP, TLS, redirects, and conditional requests with `ETag`. The new parts are the **URL frontier**, which decides what to fetch next, and a data structure you may not have met yet: the **Bloom filter**, which answers "have I seen this URL?" for billions of URLs in a few gigabytes.

## Requirements

**Functional:**

- Start from seed URLs, fetch pages, extract links, and fetch those too.
- Store page content for a downstream indexing pipeline.
- Respect `robots.txt` and crawl delays.
- Recrawl pages periodically, more often for important and fast-changing ones.
- Skip duplicates: the same URL, and the same content under different URLs.

**Non-functional:**

- **Throughput:** 1 billion pages per week.
- **Politeness:** never overload a site. This is a hard requirement, not a nicety: an impolite crawler gets blocked, and can take small sites down.
- **Robustness:** timeouts, malformed HTML, endless redirects, huge files and deliberately hostile pages must not stop the crawl.
- **Safety:** crawled content must never make the crawler reach internal systems.

**Out of scope:** ranking and the search index itself. The crawler hands content to an indexing pipeline ([Ingestion pipelines](info:ingestion-pipelines)).

## Estimates

| Quantity | Estimate |
|---|---|
| Fetch rate | 10⁹ pages / 604,800 s ≈ **1,650 pages/s** |
| Download bandwidth | 1,650 × 100 KB ≈ **165 MB/s**, about 1.3 Gbit/s |
| Content per crawl | 10⁹ × 100 KB = **100 TB** raw, roughly 30 TB compressed |
| Known URLs | about 10 billion (most pages link to pages we haven't fetched yet) |
| Frontier size | 10¹⁰ × 100 B ≈ **1 TB** |

The interesting number is concurrency. Fetching is waiting: the remote server takes hundreds of milliseconds. By Little's law ([Latency, throughput and queueing](info:latency-throughput-queueing)), with a 500 ms average fetch, `L = λW = 1,650 × 0.5 ≈ 825` fetches must be in flight at all times. Slow sites, DNS lookups and retries push that to a few thousand concurrent connections. That's I/O-bound work, which is exactly what virtual threads are for ([Virtual threads](https://balaji1202.github.io/java.info/virtual-threads.html)): a few dozen fetcher machines, each holding hundreds of connections open.

The conclusion: bandwidth and storage are large but ordinary. The hard parts are **scheduling** (thousands of fetches in flight, never more than one at a time per host) and **deduplication** over billions of URLs.

## API

A crawler has no public API, but its components talk through a few internal interfaces, and naming them makes the design concrete:

```java
import java.time.Instant;

interface Frontier {
    void enqueue(String url, double priority);       // only URLs not seen before
    Lease lease(String workerId);                    // the next URL whose host may be hit now
    void complete(Lease lease, FetchResult result);  // record status, schedule recrawl, free the host
}

record Lease(String url, String host, long fencingToken, Instant expiresAt) {}

record FetchResult(int status, String etag, String contentFingerprint, int linksFound) {}
```

A fetcher **leases** a URL instead of popping it. If the fetcher crashes, the lease expires and the URL goes back to the frontier. That's the design from [Workers, leases and fencing tokens](info:workers-leases): the fencing token lets `complete` ignore a slow fetcher whose lease has already passed to another. A page can still be fetched twice, so everything downstream must tolerate duplicates.

## The core decision: the URL frontier

The frontier answers "what next?" with two goals that pull in opposite directions:

- **Priority:** fetch important and fast-changing pages first (link-based importance scores, how often the page changed in past crawls, depth from the seeds).
- **Politeness:** at most one request at a time per host, with a delay between requests (`Crawl-delay` in `robots.txt`, or a default such as one second, longer if the host is slow or answers `429` or `503`).

A single priority queue fails politeness: the top 1,000 URLs might all be on one big site, and we'd hit it a thousand times at once. A per-host round robin fails priority. The classic answer has two stages:

1. **Front queues by priority.** New URLs land in one of a few priority queues.
2. **Back queues by host.** A router moves URLs from the front queues into one queue per host.
3. **A heap of hosts ordered by "next allowed time".** A worker takes the host at the top of the heap whose time has arrived, leases one URL from its queue, and when the fetch completes, puts the host back with `next allowed = now + delay`.

At 1,650 pages per second spread over millions of hosts, almost every host is idle almost all the time, so politeness costs little throughput as long as enough distinct hosts are ready.

**Partition by host.** Split the frontier across workers by a hash of the host name ([Partitions and keys](info:partitions-keys)). Each worker owns its hosts completely: their queues, their next-allowed times, their `robots.txt` cache and their DNS entries. Politeness then needs no coordination between machines, because only one worker ever talks to a given host. The cost: a host with millions of pages is crawled by one worker, slowly. That's what politeness asks for anyway.

## "Have I seen this URL?": the Bloom filter

Every extracted link needs a check before it enters the frontier. With 10 billion known URLs, an exact set is enormous. In Java, a `HashSet` of 100,000 short URLs took about 11 MB in a quick measurement (strings plus hash-table entries); 10 billion would be around a terabyte of RAM.

A **Bloom filter** trades exactness for size. It's an array of `m` bits and `k` hash functions:

- To **add** an item, compute `k` positions and set those bits.
- To **test** an item, check whether all `k` bits are set.

If an item was added, its bits are all set, so the filter **never gives a false negative**. But a never-added item may find all its bits set by other items: a **false positive**, at a rate you choose with the number of bits per item. Here's a small one, measured against the theory, `(1 - e^(-kn/m))^k`:

```java
import java.nio.charset.StandardCharsets;
import java.util.BitSet;

public class BloomFilter {
    private final BitSet bits;
    private final int size;       // m, in bits
    private final int hashes;     // k

    BloomFilter(int expectedItems, int bitsPerItem) {
        this.size = expectedItems * bitsPerItem;
        this.hashes = Math.max(1, (int) Math.round(bitsPerItem * Math.log(2)));
        this.bits = new BitSet(size);
    }

    void add(String item) {
        long h = hash64(item);
        int h1 = (int) h, h2 = (int) (h >>> 32);
        for (int i = 0; i < hashes; i++) {
            bits.set(Math.floorMod(h1 + i * h2, size));
        }
    }

    boolean mightContain(String item) {
        long h = hash64(item);
        int h1 = (int) h, h2 = (int) (h >>> 32);
        for (int i = 0; i < hashes; i++) {
            if (!bits.get(Math.floorMod(h1 + i * h2, size))) return false;
        }
        return true;
    }

    static long hash64(String s) {                 // FNV-1a, then a SplitMix64 finalizer
        long h = 0xcbf29ce484222325L;
        for (byte b : s.getBytes(StandardCharsets.UTF_8)) {
            h = (h ^ b) * 0x100000001b3L;
        }
        h = (h ^ (h >>> 30)) * 0xbf58476d1ce4e5b9L;
        h = (h ^ (h >>> 27)) * 0x94d049bb133111ebL;
        return h ^ (h >>> 31);
    }

    public static void main(String[] args) {
        int n = 100_000;
        System.out.println("bits/item  k  memory   theory    measured");
        for (int bitsPerItem : new int[]{5, 10, 15}) {
            var filter = new BloomFilter(n, bitsPerItem);
            for (int i = 0; i < n; i++) {
                filter.add("https://shop.example/products/" + i);
            }
            for (int i = 0; i < n; i++) {         // no false negatives, ever
                if (!filter.mightContain("https://shop.example/products/" + i)) {
                    throw new AssertionError("false negative");
                }
            }
            int falsePositives = 0;
            for (int i = 0; i < n; i++) {
                if (filter.mightContain("https://blog.example/posts/" + i)) falsePositives++;
            }
            int k = filter.hashes;
            double theory = Math.pow(1 - Math.exp(-(double) k * n / filter.size), k);
            System.out.printf("%6d    %2d  %4d KB  %6.3f%%  %6.3f%%%n", bitsPerItem, k,
                    filter.size / 8 / 1024, 100 * theory, 100.0 * falsePositives / n);
        }
    }
}
```

```
bits/item  k  memory   theory    measured
     5     3    61 KB   9.185%   9.054%
    10     7   122 KB   0.819%   0.787%
    15    10   183 KB   0.074%   0.077%
```

The `k` hash functions come from one 64-bit hash split into two halves, `h1 + i × h2`: a standard trick that behaves like independent hashes for this purpose. The measured rates track the formula closely.

At **10 bits per item**, the filter is about 90 times smaller than the `HashSet` and wrongly says "seen" for 0.8% of new URLs. For a crawler that's the right way round: a false positive means we skip a page, which we'll likely reach through another link or in the next crawl. A false negative would mean fetching pages again and again, and the filter never produces one. For 10 billion URLs at 10 bits each, the filter needs **12.5 GB**, which splits easily across the frontier partitions (each worker keeps a filter for its own hosts).

```warn header="Size the filter before you fill it"
A Bloom filter's false-positive rate depends on how many items it holds relative to its size. Fill a filter sized for 1 billion URLs with 10 billion, and it says "seen" for nearly everything: the crawl quietly stops discovering pages. Size for the expected count with headroom, monitor the fraction of set bits, and start a new filter (per crawl epoch, or chained filters) before it saturates.
```

Bloom filters can't delete items or list what they contain. Related structures fill those gaps: counting Bloom filters and cuckoo filters support deletion, HyperLogLog counts distinct items, and Count-Min sketches estimate frequencies. You've met Bloom filters before without the name: LSM engines keep one per file to skip files that can't contain a key ([An LSM engine](info:lsm-engine)).

## Data model

Three stores, each matched to its access pattern:

- **Frontier queues:** per-host queues of URLs with priority, partitioned by host hash. They must survive a worker restart, so they live in a durable log or table on each partition, with snapshots, rather than only in memory.
- **URL state:** one record per known URL, for recrawl scheduling:

```text
url_state(url_hash PK, url, host, last_fetched_at, last_status, etag, last_modified,
          content_fingerprint, change_rate, importance)
```

- **Content:** page bodies in object storage, keyed by fetch id, with the URL, time and headers as metadata. The indexing pipeline reads from here.

## Architecture

![Web crawler architecture](web-crawler-architecture.svg)

The loop (green): the frontier leases a URL whose host is allowed now; a fetcher downloads it; the page is stored, and a parser extracts links; links are normalized, checked against the Bloom filter, and only new ones go back into the frontier.

Some details on each stage:

- **Fetchers** keep a **DNS cache** (at 1,650 fetches per second, DNS itself becomes a bottleneck and a politeness problem for resolvers) and a **`robots.txt` cache** per host with a TTL of about a day.
- **Normalization** makes one page one URL: lowercase the host, remove default ports and `#fragments`, resolve relative paths, sort query parameters, strip known tracking parameters (`utm_*`). Without it the same page enters the frontier under dozens of spellings.
- **Content deduplication** catches the same content under different URLs (mirrors, print views, `?sort=` variants): a SHA-256 fingerprint for exact duplicates, SimHash or MinHash for near-duplicates.

## Deep dives

**Spider traps.** Some sites generate infinite URLs: a calendar with a "next month" link forever, session ids embedded in every link, paths that repeat (`/a/b/a/b/a/b/...`). Limit crawl depth, URL length and pages per host per crawl, and detect repeating path segments. The per-host page budget is the backstop: a trap can waste that host's budget, not the crawl's.

**The crawler as an SSRF weapon.** Crawled pages choose where your fetchers go. A page linking to `http://169.254.169.254/` or `http://10.0.0.5:8080/admin`, or redirecting there, turns your crawler into a tool for reaching your own internal network. Run fetchers in a network zone with no route to internal systems, resolve DNS first and reject private and link-local addresses (and re-check after every redirect), and limit redirect chains ([Injection and SSRF](info:injection-ssrf), [Egress control](info:egress-control)).

**Hostile content.** Set connect, read and total timeouts; cap the response size; check the content type before downloading; guard against decompression bombs (a 1 MB gzip that expands to 10 GB). HTML parsers have had serious vulnerabilities, and they process attacker-controlled input all day: run parsing in isolated workers with resource limits ([Sandboxing](info:sandboxing)).

**Being a good citizen.** Use a descriptive `User-Agent` with a contact URL. Obey `robots.txt`; if it can't be fetched for a while (a `5xx`), treat the site as disallowed rather than as open. Back off on `429` and `503`. Adapt the delay to the host's response time: a host that slows down when you crawl is telling you something.

**Freshness.** Pages change at very different rates: a news front page every minute, an old blog post never. Estimate each page's change rate from past fetches and recrawl in proportion to importance × change rate, within the weekly budget. Send `If-None-Match` and `If-Modified-Since`: a `304 Not Modified` costs a round trip and no body ([Payload costs](info:payload-costs)).

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Fetcher crashes mid-fetch | URL stuck "in progress" | Lease expires, URL returns to the frontier; downstream tolerates duplicates |
| Frontier partition lost | Its hosts stop being crawled | Durable queues with snapshots; reassign the partition and replay |
| A host hangs on every request | Connections pile up | Timeouts, a per-host circuit breaker, longer delay for that host |
| Spider trap | One host floods the frontier | Depth, URL-length and per-host page limits |
| Bloom filter saturates | Discovery silently stops | Monitor fill ratio; new filter per epoch |
| Bad parser deploy | Links stop being extracted | Canary on a slice of hosts; watch "new URLs per page" |
| Content store slow | Fetchers block on writes | Bounded buffers and backpressure to the frontier |

## Trade-offs

- **Politeness vs. throughput:** shorter delays crawl faster and get you blocked.
- **Bloom filter vs. exact set:** 1/90 of the memory vs. skipping about 0.8% of new URLs at 10 bits per item.
- **Breadth vs. freshness:** discovering new pages vs. recrawling known ones within the same budget.
- **Exact vs. near-duplicate detection:** a cheap hash vs. SimHash's extra CPU and false matches.
- **Host-partitioned frontier vs. a central one:** no coordination for politeness vs. uneven load when one host is huge.

## In the interview

**The first five minutes.** Clarify: how many pages, how fresh, what content types, what happens to the content? State the numbers: about 1,650 pages per second, 165 MB/s, 100 TB per crawl, and roughly a thousand fetches in flight by Little's law. Say the conclusion: "bandwidth and storage are large but straightforward; the design is about the frontier (priority and politeness) and deduplication at billions of URLs."

**A 45-minute plan.** In minutes: requirements and the bandwidth and concurrency numbers (0 to 6); the frontier interfaces (6 to 10); the frontier with priority and politeness, the core decision (10 to 20); the architecture and the "seen it?" Bloom filter (20 to 28); deep dives on duplicates, traps and safety (28 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. How does the frontier stay polite while keeping thousands of fetches busy? (Per-host queues, a next-allowed-time heap, partitioning by host.)
2. How do you know you've seen a URL? (Bloom filter: no false negatives, a tunable false-positive rate, 12.5 GB for 10 billion URLs.)
3. What can go wrong with hostile sites? (Traps, SSRF, decompression bombs, parser exploits.)

**Trade-offs to name:** politeness vs. throughput, false positives vs. memory, breadth vs. freshness.

**Common mistakes:**

- One global FIFO queue, with no notion of per-host politeness.
- A hash set of every URL, with no estimate of its size.
- Forgetting URL normalization, so the "seen" check misses most duplicates.
- Never mentioning `robots.txt`, or that crawled links can point inside your network.

## Summary

- At 1 billion pages per week, a crawler needs about 1,650 fetches per second and, by Little's law, hundreds to thousands of fetches in flight.
- The frontier balances priority and politeness with priority queues feeding per-host queues and a heap of next-allowed times; partitioning by host removes coordination.
- A Bloom filter answers "seen?" with no false negatives and a tunable false-positive rate: at 10 bits per URL, 0.8% false positives, measured and predicted alike.
- Normalize URLs and fingerprint content, or duplicates slip past the filter.
- Treat every page as hostile: timeouts, size caps, trap limits, isolated parsers, and fetchers that can't reach internal addresses.
