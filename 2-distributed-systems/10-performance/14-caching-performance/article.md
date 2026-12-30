# Caching for performance

A request can be served from several caches before it reaches the database: the HTTP cache on the client, a CDN, an in-process cache, Redis. Every one of them has the same two hard parts: **what's the key**, and **when is the cached value wrong**.

[Caching patterns](info:caching-patterns) covered cache-aside, write-through, and invalidation with Redis. This article looks at caches as a performance tool: when one is worth it, what decides its hit rate, and the failure modes that cost the most. The examples use **Caffeine**, the standard in-process cache for Java (Spring's cache abstraction uses it for local caches; [Caching](https://balaji1202.github.io/java.info/caching.html) on java.info shows the Spring side).

```xml
<dependency>
    <groupId>com.github.ben-manes.caffeine</groupId>
    <artifactId>caffeine</artifactId>
    <version>3.3.1</version>
</dependency>
```

## Layers on the request path

![Cache layers](caching-performance-layers.svg)

- **Browser and CDN**: HTTP caching with `Cache-Control` and `ETag` ([Payload costs](info:payload-costs)). The cheapest request is the one that never reaches you.
- **In-process cache**: a map inside your JVM. Lookups take microseconds, but each instance has its own copy, so ten instances have ten caches that fill and expire separately, and you can't invalidate them with one call.
- **Shared cache** ([Redis](info:redis)): one copy for all instances, about a millisecond away over the network.
- **The database's own buffer cache**: automatic, and the reason a cold database after a restart is slow.
- **Precomputed data**: materialized views and read models are caching built into the data design.

Each layer trades freshness for speed. The closer to the user, the faster and the harder to keep fresh.

## Is a cache worth it? Do the arithmetic

With a cache in front of an origin (the database, another service), the expected latency is:

```text
latency = cache lookup + (1 − hit rate) × origin latency
```

For a 1 ms cache in front of a 50 ms origin:

| Hit rate | Expected latency | Speed-up |
|---|---|---|
| 50% | 26 ms | 1.9× |
| 80% | 11 ms | 4.5× |
| 95% | 3.5 ms | 14× |
| 99% | 1.5 ms | 33× |

Two lessons. **Hit rate is everything**: going from 80% to 99% gains more than going from 0% to 80%. And **caches help the median far more than the tail**: with a 95% hit rate, 5% of requests still pay the full 50 ms, so the p99 is the origin's latency. Unless misses themselves are made cheap (below), a cache doesn't fix [tail latency](info:tail-latency).

## What decides the hit rate

Three things: how **skewed** the traffic is, how **big** the cache is, and the **eviction policy**. Let's measure. This program replays a million requests over 100,000 product ids. The ids follow a Zipf distribution: a few products are very popular and there's a long tail, which is typical of catalogs, feeds, and user profiles. The same stream goes into a plain LRU (a `LinkedHashMap` in access order that drops its eldest entry) and into Caffeine of the same size:

```java
import com.github.benmanes.caffeine.cache.*;
import java.util.*;

public class HitRate {
    public static void main(String[] args) {
        int keys = 100_000, requests = 1_000_000;
        int[] stream = zipfStream(keys, requests, 1.0, new Random(42));
        System.out.println("capacity   LRU hit rate   Caffeine hit rate");
        for (int capacity : new int[] {100, 1_000, 10_000, 50_000}) {
            System.out.printf("%8d   %11.1f%%   %16.1f%%%n",
                capacity, 100 * lru(stream, capacity), 100 * caffeine(stream, capacity));
        }
    }

    static double lru(int[] stream, int capacity) {
        var map = new LinkedHashMap<Integer, Boolean>(16, 0.75f, true) {     // access order
            protected boolean removeEldestEntry(Map.Entry<Integer, Boolean> e) { return size() > capacity; }
        };
        long hits = 0;
        for (int key : stream) {
            if (map.get(key) != null) hits++; else map.put(key, true);
        }
        return (double) hits / stream.length;
    }

    static double caffeine(int[] stream, int capacity) {
        Cache<Integer, Boolean> cache = Caffeine.newBuilder()
            .maximumSize(capacity)
            .executor(Runnable::run)            // evict on the calling thread: deterministic for a test
            .recordStats()
            .build();
        for (int key : stream) {
            if (cache.getIfPresent(key) == null) cache.put(key, true);
        }
        return cache.stats().hitRate();
    }

    // Key k (1-based) is requested with probability proportional to 1 / k^s.
    static int[] zipfStream(int keys, int n, double s, Random rnd) {
        double[] cdf = new double[keys];
        double sum = 0;
        for (int k = 1; k <= keys; k++) { sum += 1 / Math.pow(k, s); cdf[k - 1] = sum; }
        int[] out = new int[n];
        for (int i = 0; i < n; i++) {
            int idx = Arrays.binarySearch(cdf, rnd.nextDouble() * sum);
            out[i] = idx >= 0 ? idx : -idx - 1;
        }
        return out;
    }
}
```

```
capacity   LRU hit rate   Caffeine hit rate
     100          29.0%               41.2%
    1000          50.6%               59.0%
   10000          73.5%               77.4%
   50000          89.4%               89.6%
```

What it shows:

- **Skew makes small caches useful.** Holding 1% of the keys (1,000) serves more than half of all requests. That's because this traffic is skewed on purpose. With uniform traffic, a cache holding 1% of the keys hits about 1% of the time. Measure your real access distribution (replay a day of logs) before you size a cache.
- **Returns diminish.** Going from 10% to 50% of the key space, five times the memory, adds 12 to 16 points.
- **The policy matters most when the cache is small.** Caffeine's policy (W-TinyLFU) keeps track of how *often* keys are used, not only how recently, so a key seen once doesn't push out a popular one. That's 8 to 12 points better than LRU at 100 to 1,000 entries, and no difference at 50,000.

In production, turn on `recordStats()` and export `hitRate()`, `evictionCount()`, and `averageLoadPenalty()` as metrics. A cache whose hit rate you can't see may be silently useless, adding a lookup to every request for nothing.

## Failure modes that cost the most

### The stampede

A popular key expires, and 200 requests arrive in the same instant. All of them miss, and all of them query the backend. If the backend was already busy, the expiry of one key becomes an outage. Here are two ways to write "get from cache, load on miss", hit by 200 simultaneous requests for a product whose load takes 100 ms:

```java
// check, then load, then put
String v = naive.getIfPresent("42");
if (v == null) {
    v = loadProduct("42");
    naive.put("42", v);
}

// let the cache coordinate
String v = coalescing.get("42", id -> loadProduct(id));
```

```
check, then load, then put   backend calls 200, wall time  116 ms
cache.get(key, loader)       backend calls   1, wall time  108 ms
```

With check-then-act, every request saw the key missing before any of them stored it. Caffeine's `get(key, loader)` runs the loader once per key and makes concurrent callers for the same key wait for that one result. This is **request coalescing** (also called single-flight). Task 1 has the full program.

### Stale data

Every cache is a bet that the data doesn't change faster than you refresh it. Caffeine has two tools, and you usually want both:

```java
LoadingCache<String, String> prices = Caffeine.newBuilder()
    .refreshAfterWrite(Duration.ofMillis(300))     // after 300 ms, reload in the background
    .expireAfterWrite(Duration.ofSeconds(10))      // never serve anything older than 10 s
    .build(key -> loadPrice(key));                 // loadPrice takes 150 ms
```

Reading the price every 100 ms:

```
t=   0 ms  got v1 in 157.96 ms
t= 277 ms  got v1 in   1.43 ms
t= 380 ms  got v1 in   0.06 ms
t= 488 ms  got v1 in  10.06 ms
t= 600 ms  got v1 in   0.06 ms
t= 710 ms  got v2 in   0.04 ms
t= 821 ms  got v2 in   0.10 ms
t= 923 ms  got v2 in   0.12 ms
```

Only the very first read waited for the 150 ms load. After 300 ms, the next read (at 488 ms) started a background reload and still got the old value immediately; the new value appeared about 150 ms later. No reader ever waited for a reload. This is **stale-while-revalidate**, the same idea as the HTTP directive. `expireAfterWrite` is the hard limit: if the backend is down and refreshes keep failing, the entry is removed after 10 seconds instead of being served stale forever.

```smart header="refreshAfterWrite only refreshes keys that are read"
A key nobody reads after the refresh interval isn't reloaded. It stays until it's evicted or expires. That's usually what you want: you don't spend backend capacity on data nobody asks for.
```

Spreading expiry times (adding **jitter**: a TTL of 5 minutes ± 30 seconds) prevents many keys loaded at the same moment, for example after a deploy, from expiring at the same moment.

### Missing data and negative caching

Looking up something that doesn't exist is also expensive, and it never hits the cache, because there's nothing to store. A client (or an attacker) asking for ids that don't exist sends every request to the database. Cache the "not found" too, for a short time. Task 2 does it.

### The wrong key

A cache key must include **everything the answer depends on**: user or tenant, locale, permissions, feature flags, API version. Leave the user out of the key of a personalized response and one user sees another's data: that's a security bug, not a performance bug. Include things the answer *doesn't* depend on (a request id, a timestamp) and the hit rate drops to zero.

```warn header="Review cache keys like authorization code"
Every cache in front of per-user or per-tenant data is an access-control decision. In reviews, ask "what does this response depend on?" and check that all of it is in the key. For HTTP caches, the equivalent is `Vary` and `Cache-Control: private`.
```

### Memory

An in-process cache lives on the heap: 100,000 entries of 2 KB is 200 MB that the garbage collector must account for. Bound every cache with `maximumSize`, or `maximumWeight` with a weigher when entry sizes vary. An unbounded map used as a cache is a memory leak with a delay.

### Hiding a slow query

A cache in front of a slow query makes the median fast and leaves the query slow. When the cache is cold (after a deploy) or down (Redis restarting), the full load hits the slow query at once. Fix the query too, or make sure the system survives the cache being empty ([A Redis outage](info:redis-outage)).

## Summary

- Expected latency is `lookup + (1 − hit rate) × origin`. Hit rate is everything, and caches help the median far more than the tail.
- Hit rate depends on access skew, size, and policy. On skewed traffic, 1% of the keys served half the requests; Caffeine's frequency-aware policy beat LRU by 8 to 12 points on small caches.
- Use `cache.get(key, loader)` to coalesce concurrent misses: 200 simultaneous misses made 1 backend call instead of 200.
- Combine `refreshAfterWrite` (serve stale while reloading in the background) with `expireAfterWrite` (a hard staleness limit), and add jitter to TTLs.
- Cache "not found" briefly, put everything the answer depends on in the key, bound the cache's size, and export hit rate and evictions as metrics.
