# Rate limiting

Call GitHub's or Stripe's API too often and it answers `429 Too Many Requests` with a `Retry-After` header. Something on their side counted your requests and decided you'd had enough for now. That something is a **rate limiter**, and this article builds one. A rate limiter protects a service from abusive clients, from buggy clients stuck in a retry loop, from one noisy customer starving everyone else, and from bugs in your own clients. (A client that accidentally calls the API in a loop is more common than any attacker.)

## Decide what to limit

Two decisions come before any algorithm.

**Per what?** Per IP address, API key, user, tenant, or endpoint, or a combination. Endpoints deserve different limits: a login endpoint should allow a handful of attempts per minute, a read endpoint thousands. IP addresses alone are a weak identity: many users share one address behind an office or mobile network, and an attacker can rotate through many.

**And then what?** Reject with `429` and a `Retry-After`, queue the request, or serve a degraded response. Rejecting is the most common, and the one we build.

## Four classic algorithms

**Fixed window.** Count requests in each calendar window, say each second, and reject once the count passes the limit. It's simple and cheap: one counter per client per window. But it has a flaw at window boundaries: a client can send the full limit at the end of one window and the full limit again at the start of the next, getting twice the rate in a short time.

**Sliding window log.** Store the time of every request, and count the ones within the last second. Exact, but it costs memory per request.

**Token bucket.** A bucket holds up to *capacity* tokens and refills at a steady *rate*. Each request takes a token; with no token left, the request is rejected. A client that's been idle has a full bucket and can **burst** up to the capacity, then is held to the refill rate. This is the most common choice for APIs, because bursts are normal: a page loads and makes ten calls at once.

**Leaky bucket.** Requests join a queue that drains at a constant rate, smoothing traffic into an even flow. It suits protecting a downstream system that needs steady input.

## Three limiters in Redis

The limiter must work across every instance of your service, so its state lives in [Redis](info:redis). Here are the first three algorithms, for a limit of 10 requests per second.

Two of them are written as **Lua scripts**, small programs in the Lua language that Redis runs itself. Jedis's `eval(script, keys, args)` sends one, and Redis runs it from start to finish as if it were a single command; why that matters is the next section. You only need a little Lua to read them: `local` declares a variable, `redis.call('ZCARD', key)` runs a Redis command, `KEYS[1]` is the first key name passed from Java and `ARGV[1]` the first other argument (Lua counts from 1), and `--` starts a comment.

```java
import redis.clients.jedis.Jedis;
import java.util.List;
import java.util.UUID;

public class RateLimits {
    static final int LIMIT = 10;                                   // 10 requests per second

    // 1. Fixed window: one counter per client per calendar second
    static boolean fixedWindow(Jedis r, String client) {
        String key = "rl:fixed:" + client + ":" + System.currentTimeMillis() / 1000;
        long n = r.incr(key);                                      // atomic
        if (n == 1) r.expire(key, 2);                              // clean up after the window
        return n <= LIMIT;
    }

    // 2. Sliding window log: a sorted set of request times, scored in milliseconds
    static final String SLIDING = """
        local key, limit, window = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2])
        local t = redis.call('TIME')
        local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
        redis.call('ZREMRANGEBYSCORE', key, 0, now - window)       -- forget requests older than the window
        if redis.call('ZCARD', key) >= limit then return 0 end
        redis.call('ZADD', key, now, ARGV[3])                      -- ARGV[3]: a unique id for this request
        redis.call('PEXPIRE', key, window)
        return 1
        """;

    static boolean slidingWindow(Jedis r, String client) {
        Object ok = r.eval(SLIDING, List.of("rl:sliding:" + client),
                List.of(String.valueOf(LIMIT), "1000", UUID.randomUUID().toString()));
        return Long.valueOf(1).equals(ok);
    }

    // 3. Token bucket: capacity tokens, refilled at rate per second
    static final String BUCKET = """
        local cap, rate = tonumber(ARGV[1]), tonumber(ARGV[2])
        local t = redis.call('TIME')
        local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
        local d = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
        local tokens, ts = tonumber(d[1]), tonumber(d[2])
        if tokens == nil then tokens, ts = cap, now end            -- a new client starts with a full bucket
        tokens = math.min(cap, tokens + (now - ts) / 1000 * rate)  -- refill for the time that passed
        local ok = 0
        if tokens >= 1 then tokens = tokens - 1; ok = 1 end
        redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
        redis.call('PEXPIRE', KEYS[1], 60000)                      -- forget idle clients after a minute
        return ok
        """;

    static boolean tokenBucket(Jedis r, String client, int capacity, double rate) {
        Object ok = r.eval(BUCKET, List.of("rl:bucket:" + client),
                List.of(String.valueOf(capacity), String.valueOf(rate)));
        return Long.valueOf(1).equals(ok);
    }

    interface Limiter { boolean allow(Jedis r, String client); }

    // 10 requests 50 ms before a second boundary, 10 more 50 ms after it
    static int acrossBoundary(Jedis r, Limiter limiter, String client) {
        while (System.currentTimeMillis() % 1000 != 950) Thread.onSpinWait();
        int allowed = burst(r, 10, limiter, client);
        while (System.currentTimeMillis() % 1000 != 50) Thread.onSpinWait();
        return allowed + burst(r, 10, limiter, client);
    }

    static int burst(Jedis r, int n, Limiter limiter, String client) {
        int allowed = 0;
        for (int i = 0; i < n; i++) if (limiter.allow(r, client)) allowed++;
        return allowed;
    }

    public static void main(String[] args) throws Exception {
        String run = String.valueOf(System.nanoTime());          // fresh client ids for every run
        try (var r = new Jedis("localhost", 6379)) {
            System.out.println("fixed window  : " + acrossBoundary(r, RateLimits::fixedWindow, "a" + run) + " of 20 allowed");
            System.out.println("sliding window: " + acrossBoundary(r, RateLimits::slidingWindow, "b" + run) + " of 20 allowed");
            System.out.println("token bucket  : " + acrossBoundary(r, (j, c) -> tokenBucket(j, c, 10, 10), "c" + run) + " of 20 allowed");

            Limiter bucket = (j, c) -> tokenBucket(j, c, 10, 10);
            System.out.println("15 at once after idle : " + burst(r, 15, bucket, "d" + run) + " allowed");
            Thread.sleep(500);
            System.out.println("15 more, 0.5 s later  : " + burst(r, 15, bucket, "d" + run) + " allowed");
        }
    }
}
```

The test sends 20 requests within about 100 ms, straddling a second boundary: 10 just before it and 10 just after. The limit is 10 per second, so a correct limiter allows about 10.

```
fixed window  : 20 of 20 allowed
sliding window: 10 of 20 allowed
token bucket  : 11 of 20 allowed
15 at once after idle : 10 allowed
15 more, 0.5 s later  : 5 allowed
```

The fixed window let through **double** the limit, because the two halves of the burst landed in different windows. The sliding window was exact. The token bucket allowed its 10-token burst plus one token that refilled during the 100 ms between the halves. The last two lines show the bucket's shape: after idling, a burst of up to the capacity (10), and then the refill rate (5 tokens in half a second at 10 per second).

The scripts read the time with Redis's `TIME` command, not from the application. With several application servers, their clocks disagree by a few milliseconds or more, and a limiter fed different clocks refills buckets wrongly. Redis is one clock that every server shares. [Clocks](info:clocks) explains why server clocks drift.

## The race condition in every limiter

The fixed window uses `INCR`, and the others run as Lua scripts. That's not an accident. A limiter shared by several servers must check and update its state **atomically**. The tempting version reads the count, decides, and writes back, in three steps:

```java
import redis.clients.jedis.Jedis;
import redis.clients.jedis.JedisPool;
import redis.clients.jedis.JedisPoolConfig;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

public class RaceTest {
    static final int LIMIT = 50;

    // Read, decide, write: three separate steps
    static boolean naive(Jedis r, String key) throws InterruptedException {
        String v = r.get(key);
        int n = v == null ? 0 : Integer.parseInt(v);
        if (n >= LIMIT) return false;
        Thread.sleep(1);                                    // stands in for network latency between the steps
        r.set(key, String.valueOf(n + 1));
        return true;
    }

    // The same check-and-update as one Lua script: Redis runs it without interruption
    static final String ATOMIC = """
        local n = tonumber(redis.call('GET', KEYS[1]) or '0')
        if n >= tonumber(ARGV[1]) then return 0 end
        redis.call('SET', KEYS[1], n + 1)
        return 1
        """;

    static boolean atomic(Jedis r, String key) {
        return Long.valueOf(1).equals(r.eval(ATOMIC, List.of(key), List.of(String.valueOf(LIMIT))));
    }

    interface Check { boolean allow(Jedis r, String key) throws Exception; }

    static int attempt(JedisPool pool, String key, Check check) throws Exception {
        try (var r = pool.getResource()) { r.del(key); }
        var allowed = new AtomicInteger();
        try (var threads = Executors.newFixedThreadPool(40)) {        // 40 "servers"
            for (int i = 0; i < 200; i++) {                           // 200 attempts in total
                threads.submit(() -> {
                    try (var r = pool.getResource()) {
                        if (check.allow(r, key)) allowed.incrementAndGet();
                    }
                    return null;
                });
            }
        }
        return allowed.get();
    }

    public static void main(String[] args) throws Exception {
        var config = new JedisPoolConfig();
        config.setMaxTotal(40);
        try (var pool = new JedisPool(config, "localhost", 6379)) {
            System.out.println("naive read-then-write: " + attempt(pool, "rl:race", RaceTest::naive) + " allowed (limit 50)");
            System.out.println("atomic Lua script    : " + attempt(pool, "rl:race", RaceTest::atomic) + " allowed (limit 50)");
        }
    }
}
```

```
naive read-then-write: 200 allowed (limit 50)
atomic Lua script    : 50 allowed (limit 50)
```

The naive limiter let **everything** through: 40 threads read the same small count, all decided "under the limit", and all wrote. It's the lost update from [isolation levels](info:isolation) once more. The Lua version allowed exactly 50, because Redis runs a script from start to finish with no other command in between, just as it does with a single command.

```warn header="Scripts block Redis too"
A Lua script is atomic because nothing else runs while it does. Keep scripts short and bounded: a loop over a large collection inside a script stalls every client, just like `KEYS *`.
```

`EVAL` sends the script's text on every call. That's fine at this scale; under heavy load, load the script once with `SCRIPT LOAD` and call it by its hash with `EVALSHA` (falling back to `EVAL` if Redis answers that the script is missing, after a restart).

## Tell the client what happened

A good limiter is polite. Answer `429 Too Many Requests` with `Retry-After: <seconds>`, so well-behaved clients, including your own, know when to try again. Many APIs also send the limit, the remaining allowance and the reset time in headers, so clients can slow down before they hit the wall. GitHub's API is a good example to look at:

```bash
curl -si https://api.github.com/rate_limit | grep -i ratelimit
```

On the client side, the code that calls the API should read `Retry-After`, wait at least that long plus some jitter (see [reliability patterns](info:reliability-patterns)), and only then retry. A client that can't tell it's being throttled retries harder. The first task computes an exact `Retry-After` from the token bucket.

## Where the limiter runs

At the **edge** (an API gateway, a CDN, a load balancer) a limiter stops abuse before it costs you anything, but it knows little about your users. Inside the **application** you can limit per user, per tenant or per plan, with business rules. Most systems use both: coarse limits at the edge, precise ones in the application. [A rate-limit filter](info:rate-limit-filter) puts the token bucket into an HTTP filter.

## What goes wrong in real systems

- **Non-atomic check-and-update**, which lets bursts straight through.
- **Limiting by IP address alone.** Shared addresses punish innocent users, and attackers rotate addresses.
- **No decision about Redis failing.** The limiter is a dependency too. Decide in advance whether it fails open (allow everything) or closed (reject everything); [a rate-limit filter](info:rate-limit-filter) measures both.
- **Fixed windows** that allow double the limit at boundaries, at the worst moment.
- **Keys without expiry.** A limiter keyed by arbitrary client ids fills Redis unless every key has a TTL.
- **Silent limits** that clients can't detect.

## Summary

- Decide what to limit by (API key, user, tenant, IP, endpoint) and what happens at the limit, usually `429` with `Retry-After`.
- A fixed window is cheap but allows twice the limit around window boundaries. A sliding window log is exact but stores every request. A token bucket allows bursts up to its capacity and holds the average to its rate, which suits most APIs.
- Keep limiter state in Redis so every instance shares it, and read the time from Redis, not from each server's clock.
- Check and update atomically, with a single command or a Lua script. The read-then-write version let 200 of 200 requests through a limit of 50.
- Tell clients they're limited and when to retry, and give every limiter key a TTL.
