# Caching patterns

Caches are everywhere: HTTP `Cache-Control` headers, the browser cache, a CDN, an in-memory map inside a service, Redis. All of them have the same two problems: keeping the copy fresh, and surviving the moment it's missing.

This article covers the server-side patterns, built with [Redis](info:redis) and Jedis, and the ways caches fail under load. Those failures take down real systems. For Spring's `@Cacheable` and friends, see [Caching](https://balaji1202.github.io/java.info/caching.html); here we work one level lower, where the failures are visible.

## The four patterns

**Cache-aside** (also called lazy loading) is the most common. The application manages the cache itself: on a read, look in the cache; on a miss, load from the database and store the result with a TTL. On a write, update the database and delete the cached copy.

![Cache-aside read path](cache-aside-read-path.svg)

It's simple, and the cache only holds what's actually requested. Its risks are a stale value between a database write and the next read, and what happens when many requests miss at once.

**Read-through** is cache-aside with the loading moved into the cache library: you call `cache.get(key)` and the library calls your loader on a miss. Caffeine's `LoadingCache` works this way.

**Write-through** writes to the cache and the database together on every write. Reads are always fresh, but writes are slower and the cache fills with data nobody reads.

**Write-behind** (write-back) writes to the cache and flushes to the database later. Writes are very fast, but if the cache dies before the flush, the data is gone. Use it rarely, and only for data you can afford to lose.

## Cache-aside with Jedis

The examples in this article share a fake database: `dbLoad` sleeps 200 ms, counts its calls in an `AtomicInteger`, and finds only even ids. Here's the plain cache-aside read:

```java
static final AtomicInteger dbHits = new AtomicInteger();
static JedisPool pool;

// The "database": 200 ms per query. Even ids exist, odd ids don't.
static String dbLoad(String id) {
    dbHits.incrementAndGet();
    try { Thread.sleep(200); } catch (InterruptedException e) { throw new RuntimeException(e); }
    return Integer.parseInt(id) % 2 == 0 ? "{\"id\":" + id + ",\"name\":\"Item " + id + "\"}" : null;
}

// TTL with +/- 10% jitter, so keys written together don't expire together
static long ttl(int seconds) {
    return seconds + ThreadLocalRandom.current().nextInt(-seconds / 10, seconds / 10 + 1);
}

static String getPlain(String id) {
    try (var r = pool.getResource()) {                    // borrow a connection; returned by close()
        String v = r.get("item:" + id);
        if (v != null) return v;                          // hit
        v = dbLoad(id);                                   // miss: go to the database
        if (v != null) r.setex("item:" + id, ttl(30), v);
        return v;
    }
}
```

Every `SETEX` has a TTL, and the TTL has **jitter**: a random 10% either way. Without it, thousands of keys written together (after a deploy, say, or a cache warm-up) expire together, and the database gets all of them back in the same second.

The snippets in this article are parts of one program, `CacheLab.java`, which takes the pool size as its argument. The whole file follows the section on cache penetration.

## Invalidation: delete, don't update

When the data changes, **delete** the cached copy instead of writing the new value into it:

```java
void rename(long id, String name) throws SQLException {
    db.updateName(id, name);                 // 1. the source of truth
    try (var r = pool.getResource()) {
        r.del("item:" + id);                 // 2. the next read reloads it
    }
}
```

Writing the new value into the cache looks more efficient, but concurrent writers can reach the cache in a different order than they reached the database, leaving an old value in the cache with nothing to correct it until the TTL expires. A delete can't leave a wrong value behind: the next read loads whatever the database has. The second task walks through the interleaving.

Keep the TTL even when you invalidate on every write. It's the safety net for the write path you forgot: a script that updates the table directly, another service, a manual fix. Search your codebase for every place that writes the data you cache.

## The cache stampede

Here's the failure that hurts. A popular key, say the home page data, expires. In the next few milliseconds, hundreds of requests find the cache empty, and **every one of them** goes to the database to rebuild the same value. The database, which was calm because the cache absorbed the traffic, suddenly takes hundreds of identical expensive queries. This is a **cache stampede**, or thundering herd.

To see it, fire 200 requests for the same cold key at the same moment. Virtual threads make that a short loop; a latch releases them all together:

```java
static void burst(int n, Function<Integer, String> key, Callable1 get) throws Exception {
    var start = new CountDownLatch(1);
    try (var ex = Executors.newVirtualThreadPerTaskExecutor()) {
        for (int i = 0; i < n; i++) {
            String id = key.apply(i);
            ex.submit(() -> { start.await(); return get.call(id); });
        }
        start.countDown();                                // release them all together
    }
}
interface Callable1 { String call(String id) throws Exception; }
```

With a pool allowed to grow to 300 Redis connections:

```
cold key, plain cache-aside        DB hits = 200
```

Two hundred identical database queries, for one value.

### The pool that hid the stampede

Now run the same program with Jedis's default pool, which holds at most **8** connections:

```
cold key, plain cache-aside        DB hits = 8
```

Eight, not 200. The requests didn't all miss together: only 8 could hold a Redis connection at a time. `getPlain` keeps its connection while it loads from the database, so the other 192 waited for the pool, and by the time they got a connection, the first loaders had already written the key.

Don't take comfort from that. It means three things:

- **Your test can lie to you.** If the test's pool size differs from production's, so does the stampede.
- **The herd became latency instead.** 192 requests sat waiting for a connection for 200 ms or more.
- **Protection should be on purpose.** When the database is what you're protecting, throttle it with mechanisms you chose, not with an accident of pool size.

## Request coalescing

The fix is **request coalescing**: when several requests miss the same key at once, one loads it and the others wait for that result. Go has a library for it called `singleflight`; in Java you build it from a `ConcurrentHashMap` of in-flight loads:

```java
static final ConcurrentHashMap<String, CompletableFuture<String>> inflight = new ConcurrentHashMap<>();

static String getCoalesced(String id) throws Exception {
    try (var r = pool.getResource()) {
        String v = r.get("item:" + id);
        if (v != null) return v;
    }
    var mine = new CompletableFuture<String>();
    var existing = inflight.putIfAbsent(id, mine);
    if (existing != null) return existing.get(2, TimeUnit.SECONDS);   // someone else is loading: wait for it
    try {
        String v = dbLoad(id);
        if (v != null) try (var r = pool.getResource()) { r.setex("item:" + id, ttl(30), v); }
        mine.complete(v);
        return v;
    } catch (RuntimeException e) {
        mine.completeExceptionally(e);
        throw e;
    } finally {
        inflight.remove(id);                              // always clean up, or the key is stuck
    }
}
```

`putIfAbsent` is atomic: exactly one caller gets `null` back and becomes the loader; everyone else gets the loader's future and waits on it. Notice also that this version gives the Redis connection back before it touches the database. With the pool of 300:

```
cold key, plain cache-aside        DB hits = 200
cold key, coalesced                DB hits = 1
warm key, coalesced                DB hits = 0
```

The details matter:

- **The `finally` is essential.** If the entry leaks, every later request for that key waits on a future that never completes.
- **Waiters need a timeout.** If the loader hangs, `get(2, SECONDS)` makes the waiters fail after two seconds instead of hanging with it.
- **Errors are shared too.** If the load fails, every waiter gets the exception. That's usually right: one failure instead of 200.
- **It protects one JVM.** With 50 instances of your service, each can still send one load, so the database sees up to 50. That's usually fine. If it isn't, you need a lock per key in Redis, at a real cost in complexity.

```warn header="Not computeIfAbsent"
`inflight.computeIfAbsent(id, k -> dbLoad(k))` looks like a one-line version of the same thing. But `ConcurrentHashMap` holds a lock on part of the map while the function runs, so other keys that hash to the same bin wait for your 200 ms database call, and the function must not touch the map itself. Keep slow I/O out of `computeIfAbsent`.
```

Other defenses against stampedes:

- **TTL jitter**, as above, so keys written together don't expire together.
- **Serve stale while refreshing**: keep returning the old value and refresh it in the background. HTTP calls this `stale-while-revalidate`.
- **Early refresh**: refresh popular keys a little before they expire.
- **Warm the cache** before a launch or after a restart, before traffic arrives.

## Cache penetration: asking for what doesn't exist

If clients keep asking for ids that don't exist, every request misses the cache and finds nothing in the database. Nothing gets cached, so every request reaches the database. That's **cache penetration**. It can be a bug (a client looping over deleted ids) or an attack.

The fix is **negative caching**: remember "this doesn't exist" for a short time.

```java
static final String NONE = "\u0000none";

static String getNegative(String id) {
    try (var r = pool.getResource()) {
        String v = r.get("item:" + id);
        if (v != null) return v.equals(NONE) ? null : v;  // a cached "doesn't exist" is a hit too
        v = dbLoad(id);
        if (v == null) r.setex("item:" + id, 30, NONE);   // remember the miss briefly
        else r.setex("item:" + id, ttl(300), v);
        return v;
    }
}
```

Three rounds of 300 simultaneous requests, spread over five ids that don't exist, with the pool of 300:

```
missing ids, no negative cache     DB hits = 900
missing ids, negative cache        DB hits = 300
```

Without negative caching, all 900 requests reached the database. With it, the second and third rounds were answered from Redis. The first round still sent all 300 to the database, because they missed together, before any "doesn't exist" marker was written. That's a stampede again, and the first task fixes it.

Keep negative TTLs short, so a newly created item shows up quickly. And validate ids before the cache: an attacker can send millions of *different* nonexistent ids, and negative caching alone then fills Redis with markers. Reject malformed ids at the edge, and for a large keyspace consider a **Bloom filter**, a compact structure that answers "definitely not present" or "maybe present".

### The whole program

All the pieces above in one file. `main` takes the pool size as its argument, and reads the Redis port from `REDIS_PORT` (6379, the `se-redis` container, by default):

```java
import redis.clients.jedis.JedisPool;
import redis.clients.jedis.JedisPoolConfig;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Function;

public class CacheLab {
    static final AtomicInteger dbHits = new AtomicInteger();
    static JedisPool pool;

    // The "database": 200 ms per query. Even ids exist, odd ids don't.
    static String dbLoad(String id) {
        dbHits.incrementAndGet();
        try { Thread.sleep(200); } catch (InterruptedException e) { throw new RuntimeException(e); }
        return Integer.parseInt(id) % 2 == 0 ? "{\"id\":" + id + ",\"name\":\"Item " + id + "\"}" : null;
    }

    // TTL with +/- 10% jitter, so keys written together don't expire together
    static long ttl(int seconds) {
        return seconds + ThreadLocalRandom.current().nextInt(-seconds / 10, seconds / 10 + 1);
    }

    // Plain cache-aside
    static String getPlain(String id) {
        try (var r = pool.getResource()) {                    // borrow a connection; returned by close()
            String v = r.get("item:" + id);
            if (v != null) return v;                          // hit
            v = dbLoad(id);                                   // miss: go to the database
            if (v != null) r.setex("item:" + id, ttl(30), v);
            return v;
        }
    }

    // Cache-aside with request coalescing: one load per key per JVM
    static final ConcurrentHashMap<String, CompletableFuture<String>> inflight = new ConcurrentHashMap<>();

    static String getCoalesced(String id) throws Exception {
        try (var r = pool.getResource()) {
            String v = r.get("item:" + id);
            if (v != null) return v;
        }
        var mine = new CompletableFuture<String>();
        var existing = inflight.putIfAbsent(id, mine);
        if (existing != null) return existing.get(2, TimeUnit.SECONDS);   // someone else is loading: wait for it
        try {
            String v = dbLoad(id);
            if (v != null) try (var r = pool.getResource()) { r.setex("item:" + id, ttl(30), v); }
            mine.complete(v);
            return v;
        } catch (RuntimeException e) {
            mine.completeExceptionally(e);
            throw e;
        } finally {
            inflight.remove(id);                              // always clean up, or the key is stuck
        }
    }

    // Cache-aside that also remembers "not found" for a short time
    static final String NONE = "\u0000none";

    static String getNegative(String id) {
        try (var r = pool.getResource()) {
            String v = r.get("item:" + id);
            if (v != null) return v.equals(NONE) ? null : v;  // a cached "doesn't exist" is a hit too
            v = dbLoad(id);
            if (v == null) r.setex("item:" + id, 30, NONE);   // remember the miss briefly
            else r.setex("item:" + id, ttl(300), v);
            return v;
        }
    }

    // Fire `n` requests at the same moment, each for a key chosen by `key`
    static void burst(int n, Function<Integer, String> key, Callable1 get) throws Exception {
        var start = new CountDownLatch(1);
        try (var ex = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < n; i++) {
                String id = key.apply(i);
                ex.submit(() -> { start.await(); return get.call(id); });
            }
            start.countDown();                                // release them all together
        }
    }
    interface Callable1 { String call(String id) throws Exception; }

    static void run(String label, int n, Function<Integer, String> key, Callable1 get) throws Exception {
        dbHits.set(0);
        burst(n, key, get);
        System.out.printf("%-34s DB hits = %d%n", label, dbHits.get());
    }

    public static void main(String[] args) throws Exception {
        int poolSize = Integer.parseInt(args[0]);
        var config = new JedisPoolConfig();
        config.setMaxTotal(poolSize);
        int port = Integer.parseInt(System.getenv().getOrDefault("REDIS_PORT", "6379"));
        pool = new JedisPool(config, "localhost", port);
        System.out.println("pool size " + poolSize);

        try (var r = pool.getResource()) { r.del("item:42"); }
        run("cold key, plain cache-aside", 200, i -> "42", CacheLab::getPlain);
        try (var r = pool.getResource()) { r.del("item:42"); }
        run("cold key, coalesced", 200, i -> "42", CacheLab::getCoalesced);
        run("warm key, coalesced", 200, i -> "42", CacheLab::getCoalesced);

        // penetration: three rounds of 300 requests spread over five ids that don't exist
        String[] missing = {"1", "3", "5", "7", "9"};
        try (var r = pool.getResource()) { for (String m : missing) r.del("item:" + m); }
        dbHits.set(0);
        for (int round = 0; round < 3; round++) burst(300, i -> missing[i % 5], CacheLab::getPlain);
        System.out.printf("%-34s DB hits = %d%n", "missing ids, no negative cache", dbHits.get());
        dbHits.set(0);
        for (int round = 0; round < 3; round++) burst(300, i -> missing[i % 5], CacheLab::getNegative);
        System.out.printf("%-34s DB hits = %d%n", "missing ids, negative cache", dbHits.get());
        pool.close();
    }
}
```

Run it with a pool of 300, then of 8:

```bash
java -cp 'lib/*' CacheLab.java 300
java -cp 'lib/*' CacheLab.java 8
```

```
pool size 300
cold key, plain cache-aside        DB hits = 200
cold key, coalesced                DB hits = 1
warm key, coalesced                DB hits = 0
missing ids, no negative cache     DB hits = 900
missing ids, negative cache        DB hits = 300
pool size 8
cold key, plain cache-aside        DB hits = 8
cold key, coalesced                DB hits = 1
warm key, coalesced                DB hits = 0
missing ids, no negative cache     DB hits = 900
missing ids, negative cache        DB hits = 8
```

## What to cache, and the key

Good candidates are expensive reads that many users share and that tolerate a little staleness: product pages, configuration, permission lookups, rendered fragments. Poor candidates are data that must be exactly current (an account balance), per-user data that's rarely reread, and anything whose invalidation you can't reason about.

Design the **key** to include everything the value depends on: `product:42:en:v3` for product 42, in English, in version 3 of the format. A key that omits the user, the tenant or the language serves one person's data to another, which is a correctness bug and a privacy breach at once. The third task is about this.

Serialize values as JSON or another explicit format. Java's built-in serialization is slow, breaks across class versions, and has a long history of security problems.

## Measure the cache

A cache you don't measure is a guess. Track:

- the **hit ratio**: hits divided by lookups,
- latency with and without the cache,
- the load on the database behind it.

Jedis doesn't count hits for you; count them yourself with a `LongAdder`, or with Micrometer as in [observability and the RED method](info:observability-red).

Keep one number in mind. At a 99% hit ratio, the database sees 1 request in 100. If the cache disappears, its load multiplies by 100 at once. [Surviving a Redis outage](info:redis-outage) measures exactly that.

## Summary

- Cache-aside is the default: read the cache, load from the database on a miss, store with a TTL. Read-through, write-through and write-behind move the work around.
- On a write, update the database, then delete the cached key. Keep TTLs as a safety net, with jitter so keys don't expire together.
- A stampede is many concurrent misses for the same key. Coalesce them so one request loads and the rest wait for it: 200 database hits became 1.
- A small client pool can hide a stampede in tests by turning it into latency. Don't rely on that.
- Cache penetration is repeated lookups for keys that don't exist. Cache the "doesn't exist" result briefly and validate ids at the edge.
- Put every input the value depends on into the key. Measure the hit ratio, and remember that losing a 99% cache multiplies the database's load by 100.
