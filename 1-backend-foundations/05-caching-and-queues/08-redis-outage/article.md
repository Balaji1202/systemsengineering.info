# Surviving a Redis outage

The product page reads prices from Redis. Redis goes down. Should the page fail, or show prices straight from the database, more slowly? Usually the second. That discipline is called **graceful degradation**: when a dependency fails, serve something reduced but working instead of failing completely.

This article is a drill. We take Redis away from a running service, measure what happens, and add defenses one at a time until the service survives. The scenario, a cache that quietly carries most of the traffic disappearing, is a classic cause of outages, and [caching patterns](info:caching-patterns) predicted it: at a 99% hit ratio, losing the cache multiplies the database's load by 100.

## The drill

The service looks items up with cache-aside. Behind it sits a deliberately fragile "database": a `Semaphore(10)` lets only 10 queries run at once, each takes 50 ms, and a query that waits more than 500 ms for a slot fails. So the database tops out at about **200 queries per second**.

The load generator sends **400 requests per second for six seconds**, with realistic skew: 80% of requests go to 10 hot keys, 20% to 1,000 cold ones.

It's an **open-loop** generator: it sends each request at its scheduled time, whatever the service is doing, and measures latency from that scheduled time. A closed loop (send, wait for the reply, send the next) slows down when the service slows down, so it never shows the collapse; real users don't wait politely for each other. [Load testing](info:load-testing) comes back to this.

To keep the drill in one file, the load generator calls the service's `get` method directly on virtual threads instead of over HTTP. Each defense is switched on by a command-line word, and the first word picks the scenario:

- `healthy`: Redis is up and warm.
- `down`: Redis refuses connections (the program connects to a port where nothing listens).
- `hang`: Redis accepts connections and never answers, like a server behind a firewall that silently drops packets, or one stuck on a slow command.
- `cold`: Redis is up but empty, as after a restart.

The program needs Jedis and Caffeine, a fast, bounded in-process cache (the one java.info's [Caching](https://balaji1202.github.io/java.info/caching.html) uses behind Spring):

```xml
<dependency>
    <groupId>com.github.ben-manes.caffeine</groupId>
    <artifactId>caffeine</artifactId>
    <version>3.3.1</version>
</dependency>
```

Here it is:

```java
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import redis.clients.jedis.JedisPool;
import redis.clients.jedis.JedisPoolConfig;
import redis.clients.jedis.exceptions.JedisException;
import java.net.ServerSocket;
import java.net.Socket;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

public class OutageDrill {
    // ---- the fragile database: 10 queries at a time, 50 ms each, 500 ms queue limit ----
    static final Semaphore dbSlots = new Semaphore(10);
    static final AtomicInteger dbQueries = new AtomicInteger();

    static String dbLoad(String key) throws Exception {
        if (!dbSlots.tryAcquire(500, TimeUnit.MILLISECONDS)) throw new TimeoutException("database busy");
        try {
            dbQueries.incrementAndGet();
            Thread.sleep(50);
            return "value-of-" + key;
        } finally {
            dbSlots.release();
        }
    }

    // ---- the defences, each switchable ----
    static boolean useLocal, useCoalescing, useBreaker;
    static JedisPool redis;

    // 1. a small, bounded in-process cache with a short TTL
    static final Cache<String, String> local = Caffeine.newBuilder()
            .maximumSize(10_000).expireAfterWrite(Duration.ofSeconds(2)).build();

    // 2. request coalescing (see the caching-patterns article)
    static final ConcurrentHashMap<String, CompletableFuture<String>> inflight = new ConcurrentHashMap<>();

    static String loadCoalesced(String key) throws Exception {
        var mine = new CompletableFuture<String>();
        var existing = inflight.putIfAbsent(key, mine);
        if (existing != null) return existing.get(1, TimeUnit.SECONDS);
        try {
            String v = loadAndFill(key);
            mine.complete(v);
            return v;
        } catch (Exception e) {
            mine.completeExceptionally(e);
            throw e;
        } finally {
            inflight.remove(key);
        }
    }

    // 3. a circuit breaker around Redis: 5 errors in a row open it for 2 seconds
    static final AtomicInteger consecutiveErrors = new AtomicInteger();
    static final AtomicLong openUntil = new AtomicLong();

    static boolean redisAllowed() { return !useBreaker || System.nanoTime() > openUntil.get(); }

    static void recordRedis(boolean ok) {
        if (ok) { consecutiveErrors.set(0); return; }          // a cache miss is a success, not an error
        if (consecutiveErrors.incrementAndGet() >= 5) {
            openUntil.set(System.nanoTime() + 2_000_000_000L);
            consecutiveErrors.set(0);
        }
    }

    // ---- the read path ----
    static String get(String key) throws Exception {
        if (useLocal) {
            String v = local.getIfPresent(key);
            if (v != null) return v;
        }
        if (redisAllowed()) {
            try (var r = redis.getResource()) {
                String v = r.get("item:" + key);
                recordRedis(true);
                if (v != null) {
                    if (useLocal) local.put(key, v);
                    return v;
                }
            } catch (JedisException e) {
                recordRedis(false);                            // Redis failed: fall through to the database
            }
        }
        return useCoalescing ? loadCoalesced(key) : loadAndFill(key);
    }

    static String loadAndFill(String key) throws Exception {
        String v = dbLoad(key);
        if (useLocal) local.put(key, v);
        if (redisAllowed()) {
            try (var r = redis.getResource()) {
                r.setex("item:" + key, 60, v);
                recordRedis(true);
            } catch (JedisException e) {
                recordRedis(false);
            }
        }
        return v;
    }

    // ---- the open-loop load generator ----
    static String pickKey(Random rnd) {                         // 80% of requests go to 10 hot keys
        return rnd.nextInt(100) < 80 ? "hot-" + rnd.nextInt(10) : "cold-" + rnd.nextInt(1000);
    }

    static void load(int rps, int seconds) throws Exception {
        var latencies = new ConcurrentLinkedQueue<Long>();
        var errors = new AtomicInteger();
        var rnd = new Random(42);
        dbQueries.set(0);
        long start = System.nanoTime(), interval = 1_000_000_000L / rps;
        int total = rps * seconds;
        try (var ex = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < total; i++) {
                long due = start + i * interval;               // send on schedule, whatever the service does
                long wait = due - System.nanoTime();
                if (wait > 0) TimeUnit.NANOSECONDS.sleep(wait);
                String key = pickKey(rnd);
                ex.submit(() -> {
                    try {
                        get(key);
                    } catch (Exception e) {
                        errors.incrementAndGet();
                    }
                    latencies.add((System.nanoTime() - due) / 1_000_000);   // measured from when it was due
                });
            }
        }
        var sorted = latencies.stream().sorted().toList();
        System.out.printf("errors %5.1f%%  p50 %4d ms  p99 %5d ms  DB queries/s %4d%n",
                100.0 * errors.get() / total, sorted.get(sorted.size() / 2),
                sorted.get(sorted.size() * 99 / 100), dbQueries.get() / seconds);
    }

    // A "Redis" that accepts connections and never answers
    static int startHangingServer() throws Exception {
        var server = new ServerSocket(0);
        var held = new ArrayList<Socket>();
        Thread.ofVirtual().start(() -> {
            try { while (true) held.add(server.accept()); } catch (Exception e) { /* closed */ }
        });
        return server.getLocalPort();
    }

    public static void main(String[] args) throws Exception {
        var opts = Set.of(args);
        useLocal = opts.contains("local");
        useCoalescing = opts.contains("coalesce");
        useBreaker = opts.contains("breaker");
        int poolSize = opts.contains("pool100") ? 100 : 8;     // 8 is the default

        int port = switch (args[0]) {
            case "healthy", "cold" -> 6379;                    // cold: Redis is up but empty
            case "down" -> 6390;                               // nothing listens here: connection refused
            case "hang" -> startHangingServer();
            default -> throw new IllegalArgumentException(args[0]);
        };
        var config = new JedisPoolConfig();
        config.setMaxTotal(poolSize);
        redis = new JedisPool(config, "localhost", port, 50);  // 50 ms connect and read timeout

        if (args[0].equals("healthy")) {                       // warm the cache, as in normal operation
            try (var r = redis.getResource()) {
                for (int i = 0; i < 10; i++) r.setex("item:hot-" + i, 60, "value-of-hot-" + i);
                for (int i = 0; i < 1000; i++) r.setex("item:cold-" + i, 60, "value-of-cold-" + i);
            }
        }
        if (args[0].equals("cold")) {                          // as if Redis had just restarted empty
            try (var r = redis.getResource()) {
                for (int i = 0; i < 10; i++) r.del("item:hot-" + i);
                for (int i = 0; i < 1000; i++) r.del("item:cold-" + i);
            }
        }
        System.out.print(String.join(" ", args) + ": ");
        load(400, 6);
        redis.close();
        System.exit(0);
    }
}
```

Run a scenario with, for example, `java -cp 'lib/*' OutageDrill.java down local coalesce`.

## The results

One run per row, on a laptop; your numbers will differ, the shape won't:

```
healthy:                      errors   0.0%  p50    0 ms  p99     6 ms  DB queries/s    0
down:                         errors  47.1%  p50  505 ms  p99   559 ms  DB queries/s  211
down local:                   errors   0.0%  p50    0 ms  p99   180 ms  DB queries/s   93
down local coalesce:          errors   0.0%  p50    0 ms  p99    86 ms  DB queries/s   81
down local coalesce breaker:  errors   0.0%  p50    0 ms  p99    85 ms  DB queries/s   81
```

Read it like an incident report.

**Healthy:** the warm cache absorbs everything. The database sees nothing.

**Redis down, nothing protecting the database:** every request now goes to a database that can serve 200 per second while 400 arrive. It saturates at 211 queries per second, requests queue until they time out, and **47% of requests fail**. The median request waits half a second. Nobody touched the database, and it's on fire.

**Each defense** removes part of the load:

1. **A local cache** removed all the errors and cut the database's load by more than half. With 80% of traffic on 10 hot keys, each instance's own memory catches most of it.
2. **Coalescing** trimmed the load further: concurrent misses for the same key share one database query, as in [caching patterns](info:caching-patterns).
3. **The circuit breaker made no difference.** That's correct, and instructive. When Redis *refuses* connections, each attempt fails in well under a millisecond, so skipping Redis saves almost nothing.

## The three defenses

![The read path with its defenses](redis-outage-defenses.svg)

**1. An in-process cache** with a short TTL. It works without Redis, so it survives the outage, and it shaves load in normal times too. Two seconds of staleness is acceptable for most read-heavy data, and it must be **bounded** (`maximumSize`): an unbounded map grows during exactly the outage it's meant to survive, until the JVM runs out of memory.

**2. Request coalescing**, the `CompletableFuture` map from [caching patterns](info:caching-patterns). Without Redis to share the work across instances, each instance still makes at most one load per key at a time.

**3. A circuit breaker** around Redis. After 5 consecutive errors, it stops calling Redis for 2 seconds and goes straight to the fallback; then it lets calls through again, and either they succeed and it stays closed, or they fail and it opens again. Two details matter. A cache **miss** isn't an error: count only exceptions, or a cold cache will trip the breaker. And the breaker must close again on its own; a breaker that stays open is an outage of its own. In production, prefer a tested library such as Resilience4j (see [Resilience](https://balaji1202.github.io/java.info/resilience.html)), but write one once, as here, so you know what it does.

## The hang: where the breaker earns its keep

A **hang** is worse than a refusal: every call waits for its full timeout. The same load, with the local cache and coalescing on, with and without the breaker:

```
hang local coalesce:          errors   7.6%  p50    0 ms  p99  6253 ms  DB queries/s   86
hang local coalesce breaker:  errors   0.0%  p50    0 ms  p99   131 ms  DB queries/s   82
```

Without the breaker, the p99 was **over 6 seconds, though the Redis timeout was 50 ms**. (A second run gave 4.1% errors and the same p99, so the error rate wobbles while the shape holds.) The timeout was fine. The *pool* was the bottleneck: `JedisPool` holds **8** connections by default, and each call to a hung Redis keeps one for its full 50 ms. That's at most about 160 Redis calls per second, and 400 requests per second were arriving, each wanting a connection, some twice (a read, then a write after the database load). The rest waited for a pooled connection, and that queue grew for as long as the load lasted. Coalescing waiters time out after a second, which is where the errors come from.

With the breaker, after five timeouts the service stopped calling Redis at all, the queue never formed, and the p99 dropped to 131 ms. A breaker turns a **slow** failure into a **fast** one.

Two lessons:

- **A socket timeout doesn't bound the wait for a connection.** Set the pool's maximum wait too (`config.setMaxWait(...)`), so a starved pool fails fast instead of queueing forever. The drill deliberately leaves it unset, as the defaults do.
- **Know your pool sizes.** The third task shows what a bigger pool changes, and what it doesn't.

## Shedding load

When the database is saturated anyway, it's better to reject some requests quickly than to serve all of them slowly. **Load shedding** answers `503` with `Retry-After` at once when the service is overloaded, so the requests it does accept are served well. The drill's database does a crude version itself: `tryAcquire` with a 500 ms limit. Putting a `Semaphore.tryAcquire` with a short wait at the front of a handler is the simplest form; [latency, throughput and queueing](info:latency-throughput-queueing) explains why queues that are allowed to grow ruin latency for everyone.

## Write a runbook

Measure first, then write down what the on-call engineer should do when this happens for real. A **runbook** for "Redis down" fits in five lines, in this order:

1. **Symptom**: what the on-call engineer sees, with the alert's exact text (for example, "cache error rate above 5% for 2 minutes" or "breaker open").
2. **Confirm**: Redis health, the cache hit ratio, the breaker's state, database queries per second.
3. **Safe first action**: what to do, and what not to do. Don't restart the database. Confirm the breaker is open; if there's a switch to lengthen the local cache's TTL, use it.
4. **Verify recovery**: error rate, p99 and database load back to normal.
5. **Escalate**: who to call, and when.

The first line of a runbook says what to do first, not how the architecture works. It's read at 3 a.m., under stress. [Runbooks and on-call](info:runbooks-on-call) covers writing them in depth.

## What goes wrong in real systems

- **Testing with a closed loop**, which hides the collapse.
- **Defaults nobody chose**: a pool of 8, no maximum wait, waiters with no timeout.
- **A breaker that counts misses as failures**, or that never closes again.
- **A local cache with no size bound**, which runs out of memory during the outage.
- **Restarting Redis empty at full load.** The database receives the whole herd at once. Warm the cache first, or ramp the traffic back up.

## Summary

- When a cache that absorbs most reads disappears, the database behind it receives the full load at once. In the drill, 47% of requests failed though the database itself was healthy.
- Three defenses turned that into zero errors: a small, bounded in-process cache; request coalescing; and a circuit breaker around Redis.
- A refused connection fails instantly; a hang holds a pooled connection for its full timeout. Without a breaker, a hanging Redis pushed the p99 past 6 seconds with a 50 ms timeout, because requests queued for the pool's 8 connections.
- Bound the wait for a pooled connection as well as the socket timeout, and know your pool sizes.
- Load-test with an open loop, measured from each request's scheduled time.
- Shed load when saturated, and write a short runbook that starts with what to do first.
