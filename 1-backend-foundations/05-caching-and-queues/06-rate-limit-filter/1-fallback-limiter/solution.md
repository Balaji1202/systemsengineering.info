The local limiter is the token bucket again, in a `ConcurrentHashMap`. `compute` runs the update for one key atomically, and here that's appropriate: the function is a few arithmetic operations, with no I/O inside.

```java
// A token bucket per key, in this JVM only: the fallback when Redis is unavailable
static class LocalLimiter {
    record Bucket(double tokens, long at) {}
    final ConcurrentHashMap<String, Bucket> buckets = new ConcurrentHashMap<>();
    final int capacity;
    final double rate;

    LocalLimiter(int capacity, double rate) { this.capacity = capacity; this.rate = rate; }

    boolean allow(String key) {
        long now = System.nanoTime();
        boolean[] ok = {false};
        buckets.compute(key, (k, b) -> {                    // atomic per key, and cheap: no I/O inside
            double tokens = b == null ? capacity
                    : Math.min(capacity, b.tokens() + (now - b.at()) / 1e9 * rate);
            if (tokens >= 1) { tokens -= 1; ok[0] = true; }
            return new Bucket(tokens, now);
        });
        return ok[0];
    }
}
```

The filter takes a `LocalLimiter` instead of the `failOpen` flag, and the `catch` block uses it:

```java
} catch (JedisException e) {                        // Redis is down, slow, or the pool is empty
    if (!fallback.allow(client)) {                  // degrade to a per-instance limit
        ex.getResponseHeaders().set("Retry-After", "1");
        respond(ex, 429, "rate limit exceeded\n");
        return;
    }
}
```

In `main`, each instance gets its share of the shared limit:

```java
int instances = Integer.parseInt(System.getenv().getOrDefault("INSTANCES", "1"));
...
server.createContext("/orders", ex -> respond(ex, 200, "ok\n"))
      .getFilters().add(new RateLimitFilter(redis, 20, 10,
                  new LocalLimiter(Math.max(1, 20 / instances), 10.0 / instances)));
```

With `REDIS_PORT=6390 INSTANCES=2`, one instance answers:

```
key A, 100 at once      : {200=10, 429=90}
key B, 10 at once       : {200=10}
key A, 20 more after 1 s: {200=5, 429=15}
```

Each instance allows half the capacity and half the rate, so with two instances behind a load balancer that spreads requests evenly, the total is close to the shared limit. The limits are approximate: a load balancer that sends one client mostly to one instance makes that client's limit tighter than intended, and the local buckets forget everything on a restart. That's acceptable for a fallback. Count the fallbacks with a metric and alert on them, because "Redis is down" is still an incident, even when the API survives it.

Clean up idle entries in a real service (Caffeine with `expireAfterAccess` does it for you); otherwise a flood of random keys during an outage fills the heap.
