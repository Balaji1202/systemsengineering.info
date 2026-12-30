The prediction is **5**: one load per missing id. In the first round, coalescing makes the 60 requests for each id share one database call; that call writes the "doesn't exist" marker; rounds two and three find the marker in Redis.

`getBoth` is `getCoalesced` with the marker handling from `getNegative`. The loader writes the marker or the value, and waiters receive `null` for a missing id, just like the loader:

```java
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
```

In `main`, a third penetration run goes before `pool.close()`; it clears the markers the previous run left, so it starts cold:

```java
try (var r = pool.getResource()) { for (String m : missing) r.del("item:" + m); }
dbHits.set(0);
for (int round = 0; round < 3; round++) burst(300, i -> missing[i % 5], CacheLab::getBoth);
System.out.printf("%-34s DB hits = %d%n", "missing ids, negative + coalescing", dbHits.get());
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
