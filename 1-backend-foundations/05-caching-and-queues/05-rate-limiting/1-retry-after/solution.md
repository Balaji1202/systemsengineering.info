A rejected request has `tokens < 1`. At `rate` tokens per second, the missing `1 - tokens` arrive in `(1 - tokens) / rate` seconds:

```java
import redis.clients.jedis.Jedis;
import java.util.List;

public class RetryAfter {
    // Returns 0 if allowed, otherwise the milliseconds until one token is available
    static final String BUCKET = """
        local cap, rate = tonumber(ARGV[1]), tonumber(ARGV[2])
        local t = redis.call('TIME')
        local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
        local d = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
        local tokens, ts = tonumber(d[1]), tonumber(d[2])
        if tokens == nil then tokens, ts = cap, now end
        tokens = math.min(cap, tokens + (now - ts) / 1000 * rate)
        local wait = 0
        if tokens >= 1 then
            tokens = tokens - 1
        else
            wait = math.ceil((1 - tokens) / rate * 1000)
        end
        redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
        redis.call('PEXPIRE', KEYS[1], 60000)
        return wait
        """;

    static long waitMs(Jedis r, String client, int capacity, double rate) {
        return (Long) r.eval(BUCKET, List.of("rl:bucket:" + client),
                List.of(String.valueOf(capacity), String.valueOf(rate)));
    }

    public static void main(String[] args) throws Exception {
        String client = "c" + System.nanoTime();
        try (var r = new Jedis("localhost", 6379)) {
            for (int i = 1; i <= 4; i++) {
                long wait = waitMs(r, client, 3, 2);           // burst 3, then 2 per second
                System.out.println(wait == 0 ? "200"
                        : "429  Retry-After: " + (long) Math.ceil(wait / 1000.0) + "  (" + wait + " ms)");
            }
            Thread.sleep(300);
            long wait = waitMs(r, client, 3, 2);
            System.out.println("after 300 ms: " + (wait == 0 ? "200" : "429, wait " + wait + " ms"));
        }
    }
}
```

A typical run:

```
200
200
200
429  Retry-After: 1  (497 ms)
429, wait 188 ms
```

The fourth request needs one token, which takes 500 ms at 2 per second; a few milliseconds had already passed, so 497 ms remained. `Retry-After` takes whole seconds, so round **up**: rounding down to 0 would invite an immediate retry that's sure to fail. 300 ms later the bucket held about 0.6 tokens, so the wait was down to about 200 ms.

Redis turns a Lua number into an integer reply by dropping the fraction, which is why the script rounds up with `math.ceil` itself. Rejected requests don't consume anything here, so a client that retries early doesn't push its own wait further out. Some APIs deliberately do charge rejected requests, to punish clients that ignore `Retry-After`.
