The prediction is **5**: one load per missing id. In the first round, coalescing makes the 60 requests for each id share one database call; that call writes the "doesn't exist" marker; rounds two and three find the marker in Redis.

`getBoth` is `getCoalesced` with the marker handling from `getNegative`. The loader writes the marker or the value, and waiters receive `null` for a missing id, just like the loader:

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

    // Negative caching and coalescing together
    static String getBoth(String id) throws Exception {
        try (var r = pool.getResource()) {
            String v = r.get("item:" + id);
            if (v != null) return v.equals(NONE) ? null : v;
        }
        var mine = new CompletableFuture<String>();
        var existing = inflight.putIfAbsent(id, mine);
        if (existing != null) return existing.get(2, TimeUnit.SECONDS);
        try {
            String v = dbLoad(id);
            try (var r = pool.getResource()) {
                if (v == null) r.setex("item:" + id, 30, NONE);
                else r.setex("item:" + id, ttl(300), v);
            }
            mine.complete(v);
            return v;
        } catch (RuntimeException e) {
            mine.completeExceptionally(e);
            throw e;
        } finally {
            inflight.remove(id);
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
        pool = new JedisPool(config, "localhost", 6379);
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
        try (var r = pool.getResource()) { for (String m : missing) r.del("item:" + m); }
        dbHits.set(0);
        for (int round = 0; round < 3; round++) burst(300, i -> missing[i % 5], CacheLab::getBoth);
        System.out.printf("%-34s DB hits = %d%n", "missing ids, negative + coalescing", dbHits.get());
        pool.close();
    }
}
```

Run it with `java -cp 'lib/*' CacheLab.java 300`, then with `8`:

```
pool size 300
cold key, plain cache-aside        DB hits = 200
cold key, coalesced                DB hits = 1
warm key, coalesced                DB hits = 0
missing ids, no negative cache     DB hits = 900
missing ids, negative cache        DB hits = 300
missing ids, negative + coalescing DB hits = 5
pool size 8
cold key, plain cache-aside        DB hits = 8
cold key, coalesced                DB hits = 1
warm key, coalesced                DB hits = 0
missing ids, no negative cache     DB hits = 900
missing ids, negative cache        DB hits = 8
missing ids, negative + coalescing DB hits = 5
```

With coalescing, the result no longer depends on the pool size: 1 load for the hot key and 5 for the missing ids, whatever the pool. Without it, the database load is whatever the pool happens to let through. Note also that "no negative cache" is 900 with either pool: when the ids don't exist, nothing is ever written, so not even an accidentally small pool helps.
