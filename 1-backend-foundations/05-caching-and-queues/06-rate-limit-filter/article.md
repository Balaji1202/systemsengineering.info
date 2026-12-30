# A rate-limit filter

A rate limiter that lives in a test script protects nothing. It has to sit in front of every handler, decide in a millisecond or two, and keep behaving sensibly when Redis, the store it depends on, goes away. This article puts the token bucket from [rate limiting](info:rate-limiting) into an HTTP **filter**: code that wraps a server's handlers and can stop a request before it reaches them. Then it takes Redis away and measures what the API does.

## The decisions

Four decisions come before any code:

- **Key**: the `X-API-Key` header, falling back to the client's address.
- **Algorithm**: the token bucket from [rate limiting](info:rate-limiting), as a Lua script, so it's atomic across servers.
- **Never slow the API down**: Redis gets 50 ms to answer, and a request waits at most 50 ms for a pooled connection.
- **A failure policy decided in advance**: when Redis is down, either **fail open** (let requests through, unlimited) or **fail closed** (reject them with `503`).

The JDK's built-in HTTP server, `com.sun.net.httpserver`, has a `Filter` hook, which is all the middleware we need:

```java
import com.sun.net.httpserver.*;
import redis.clients.jedis.JedisPool;
import redis.clients.jedis.JedisPoolConfig;
import redis.clients.jedis.exceptions.JedisException;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.Executors;

public class RateLimitedServer {
    static final String BUCKET = """
        local cap, rate = tonumber(ARGV[1]), tonumber(ARGV[2])
        local t = redis.call('TIME')
        local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
        local d = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
        local tokens, ts = tonumber(d[1]), tonumber(d[2])
        if tokens == nil then tokens, ts = cap, now end
        tokens = math.min(cap, tokens + (now - ts) / 1000 * rate)
        local ok = 0
        if tokens >= 1 then tokens = tokens - 1; ok = 1 end
        redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
        redis.call('PEXPIRE', KEYS[1], 60000)
        return ok
        """;

    static class RateLimitFilter extends Filter {
        final JedisPool redis;
        final int capacity, rate;
        final boolean failOpen;

        RateLimitFilter(JedisPool redis, int capacity, int rate, boolean failOpen) {
            this.redis = redis; this.capacity = capacity; this.rate = rate; this.failOpen = failOpen;
        }

        @Override public String description() { return "token-bucket rate limit"; }

        @Override public void doFilter(HttpExchange ex, Chain chain) throws IOException {
            String client = ex.getRequestHeaders().getFirst("X-API-Key");
            if (client == null) client = ex.getRemoteAddress().getAddress().getHostAddress();
            try (var r = redis.getResource()) {
                Object ok = r.eval(BUCKET, List.of("rl:" + client),
                        List.of(String.valueOf(capacity), String.valueOf(rate)));
                if (!Long.valueOf(1).equals(ok)) {
                    ex.getResponseHeaders().set("Retry-After", "1");
                    respond(ex, 429, "rate limit exceeded\n");
                    return;
                }
            } catch (JedisException e) {                        // Redis is down, slow, or the pool is empty
                if (!failOpen) {
                    respond(ex, 503, "rate limiter unavailable\n");
                    return;
                }
                System.err.println("rate limiter failed open: " + e.getMessage());   // alert on this
            }
            chain.doFilter(ex);                                 // the request goes on to the handler
        }
    }

    static void respond(HttpExchange ex, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        ex.sendResponseHeaders(status, bytes.length);
        try (var out = ex.getResponseBody()) { out.write(bytes); }
    }

    public static void main(String[] args) throws IOException {
        int redisPort = Integer.parseInt(System.getenv().getOrDefault("REDIS_PORT", "6379"));
        boolean failOpen = Boolean.parseBoolean(System.getenv().getOrDefault("FAIL_OPEN", "false"));

        var config = new JedisPoolConfig();
        config.setMaxTotal(64);
        config.setMaxWait(java.time.Duration.ofMillis(50));   // don't queue for a connection for long
        var redis = new JedisPool(config, "localhost", redisPort, 50);   // 50 ms connect and read timeout

        var server = HttpServer.create(new InetSocketAddress(8080), 0);
        server.createContext("/orders", ex -> respond(ex, 200, "ok\n"))
              .getFilters().add(new RateLimitFilter(redis, 20, 10, failOpen));   // burst 20, then 10 per second
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println("listening on :8080, fail " + (failOpen ? "open" : "closed"));
    }
}
```

`chain.doFilter(ex)` passes the request to the next filter or the handler; returning without calling it ends the request. Run it with Redis up:

```bash
java -cp 'lib/*' RateLimitedServer.java
```

To hammer it, this client sends requests in parallel with `java.net.http` (see [HTTP client](https://balaji1202.github.io/java.info/http-client.html)) and counts the status codes:

```java
import java.net.URI;
import java.net.http.*;
import java.util.Map;
import java.util.concurrent.*;

public class Hammer {
    static final HttpClient http = HttpClient.newHttpClient();

    // Send n requests at once with one API key; count responses by status
    static Map<Integer, Integer> fire(int n, String apiKey) throws Exception {
        var counts = new ConcurrentSkipListMap<Integer, Integer>();
        try (var ex = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < n; i++) {
                ex.submit(() -> {
                    var req = HttpRequest.newBuilder(URI.create("http://localhost:8080/orders"))
                            .header("X-API-Key", apiKey).build();
                    int status = http.send(req, HttpResponse.BodyHandlers.discarding()).statusCode();
                    counts.merge(status, 1, Integer::sum);
                    return null;
                });
            }
        }
        return counts;
    }

    public static void main(String[] args) throws Exception {
        String run = String.valueOf(System.currentTimeMillis());
        System.out.println("key A, 100 at once      : " + fire(100, "A" + run));
        System.out.println("key B, 10 at once       : " + fire(10, "B" + run));
        Thread.sleep(1000);
        System.out.println("key A, 20 more after 1 s: " + fire(20, "A" + run));
    }
}
```

```
key A, 100 at once      : {200=20, 429=80}
key B, 10 at once       : {200=10}
key A, 20 more after 1 s: {200=11, 429=9}
```

The burst of 100 got exactly the bucket's capacity, 20. Key B has its own bucket, so key A's exhaustion didn't touch it. A second later, about 10 tokens had refilled, plus one while the 20 requests were in flight. Runs vary: the bucket refills at 10 tokens a second while the 100 requests are still arriving, so if opening 100 connections takes your machine most of a second (a cold JVM, Docker on macOS), you'll see up to about 30 allowed instead of 20.

### The failure policy, measured

Now take Redis away. Pointing the server at a port where nothing listens fails the same way (connection refused) without stopping `se-redis`:

```bash
REDIS_PORT=6390 FAIL_OPEN=true  java -cp 'lib/*' RateLimitedServer.java
REDIS_PORT=6390 FAIL_OPEN=false java -cp 'lib/*' RateLimitedServer.java
```

Run the client against each. The first line of its output, failing open:

```
key A, 100 at once      : {200=100}
```

And failing closed:

```
key A, 100 at once      : {503=100}
```

Failing open kept the API up with **no limiting at all**, and the log filled with `rate limiter failed open: Failed to connect to localhost:6390` (and, under the burst, `Could not get a resource from the pool`). Failing closed protected the backend, and the API was down for everyone.

Neither is right in general. A public, abuse-prone API usually fails closed, or better, falls back to a coarse in-process limit per instance (a bucket in a `ConcurrentHashMap`). An internal API usually fails open, with an alert. What matters is that someone decided, in writing, before the incident; otherwise the behavior is whatever the exception handler happens to do.

```warn header="Bound the wait for a pooled connection"
`setMaxWait` matters as much as the socket timeout. Without it, when the pool is empty, `getResource()` waits indefinitely, and a slow Redis turns into requests that hang. [Surviving a Redis outage](info:redis-outage) measures what that does to latency.
```

## What goes wrong in real systems

- **A limiter with no failure policy**, so an outage decides for you.
- **No timeout on Redis calls**, so a slow Redis makes every request slow.
- **An unbounded wait for a pooled connection**, so requests hang when the pool is empty.
- **Failing open silently.** The API looks healthy while nothing is limited; log and alert every time it happens.

## Summary

- A filter wraps handlers and can stop a request before it reaches them. `chain.doFilter` passes the request on; returning without calling it ends the request.
- Run the token bucket as a Lua script in Redis, so the check and update are atomic across servers.
- Give the limiter's Redis calls strict time limits: a short socket timeout and a bounded wait for a pooled connection.
- Decide in advance whether the limiter fails open (API up, no limits) or closed (backend protected, API down), and alert when it happens. A local per-instance bucket is a middle ground.
