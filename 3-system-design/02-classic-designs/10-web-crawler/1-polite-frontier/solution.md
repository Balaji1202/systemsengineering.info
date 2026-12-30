Per-host queues, plus a heap of hosts ordered by the time each may next be contacted. A host is in the heap only while it isn't being fetched, which is what guarantees one fetch at a time.

```java
import java.util.*;

public class PoliteFrontier {
    private final Map<String, ArrayDeque<String>> hostQueues = new HashMap<>();
    private final PriorityQueue<HostSlot> ready =
            new PriorityQueue<>(Comparator.comparingLong(HostSlot::nextAllowedMs));
    private final Set<String> scheduled = new HashSet<>();   // hosts in the heap or being fetched
    private final long delayMs;

    record HostSlot(String host, long nextAllowedMs) {}
    record Lease(String host, String url) {}

    PoliteFrontier(long delayMs) { this.delayMs = delayMs; }

    void enqueue(String host, String url, long nowMs) {
        hostQueues.computeIfAbsent(host, h -> new ArrayDeque<>()).add(url);
        if (scheduled.add(host)) ready.add(new HostSlot(host, nowMs));
    }

    // The next URL whose host may be contacted at nowMs, or null if none is due yet.
    Lease lease(long nowMs) {
        HostSlot top = ready.peek();
        if (top == null || top.nextAllowedMs() > nowMs) return null;
        ready.poll();
        return new Lease(top.host(), hostQueues.get(top.host()).poll());
    }

    // Called when the fetch finishes: the host becomes eligible again after the delay.
    void complete(Lease lease, long nowMs) {
        if (hostQueues.get(lease.host()).isEmpty()) {
            scheduled.remove(lease.host());
        } else {
            ready.add(new HostSlot(lease.host(), nowMs + delayMs));
        }
    }

    public static void main(String[] args) {
        var frontier = new PoliteFrontier(1_000);
        var random = new Random(3);
        int urls = 0;
        for (int h = 0; h < 1_000; h++) {
            int pages = h < 10 ? 200 : 1 + random.nextInt(20);   // ten big sites, many small ones
            for (int p = 0; p < pages; p++, urls++) {
                frontier.enqueue("host" + h + ".example", "/page/" + p, 0);
            }
        }

        // Simulate 50 fetchers; each fetch takes 100 to 600 ms.
        record InFlight(Lease lease, long doneMs) {}
        var inFlight = new PriorityQueue<InFlight>(Comparator.comparingLong(InFlight::doneMs));
        Map<String, Long> lastStart = new HashMap<>(), lastEnd = new HashMap<>();
        long minGap = Long.MAX_VALUE;
        int fetched = 0;
        for (long now = 0; fetched < urls; now++) {
            while (!inFlight.isEmpty() && inFlight.peek().doneMs() <= now) {
                var done = inFlight.poll();
                lastEnd.put(done.lease().host(), now);
                frontier.complete(done.lease(), now);
                fetched++;
            }
            Lease lease;
            while (inFlight.size() < 50 && (lease = frontier.lease(now)) != null) {
                Long previousEnd = lastEnd.get(lease.host());
                if (lastStart.containsKey(lease.host())) {
                    if (previousEnd == null || previousEnd < lastStart.get(lease.host())) {
                        throw new AssertionError("two fetches in flight for " + lease.host());
                    }
                    minGap = Math.min(minGap, now - previousEnd);
                }
                lastStart.put(lease.host(), now);
                inFlight.add(new InFlight(lease, now + 100 + random.nextInt(500)));
            }
            if (fetched == urls) {
                System.out.printf("fetched %,d URLs in %.1f simulated s; smallest gap per host: %d ms%n",
                        urls, now / 1000.0, minGap);
            }
        }
    }
}
```

```bash
java PoliteFrontier.java
```

```
fetched 12,424 URLs in 321.1 simulated s; smallest gap per host: 1000 ms
```

The smallest gap is exactly the delay, and the assertion for overlapping fetches never fired.

**What dominates the time:** the ten big sites. Each has 200 pages, and each page costs the one-second delay plus a fetch of about 350 ms on average, so a big site needs about 200 × 1.35 s ≈ 270 s no matter how many fetchers we have. The small sites finish in the first minute, and then most of the 50 fetchers sit idle waiting for the big hosts.

That's the real behavior of a polite crawler: total crawl time is bounded below by the largest host. Two consequences for the design:

- Throughput comes from **many distinct hosts** being ready, not from more fetchers. Keep the frontier full of hosts, not only of URLs.
- For a huge site that allows it (a higher `Crawl-delay` budget, or an agreement with the operator), you can allow a few concurrent connections per host; otherwise accept that big sites are crawled slowly and prioritize their important pages first.
