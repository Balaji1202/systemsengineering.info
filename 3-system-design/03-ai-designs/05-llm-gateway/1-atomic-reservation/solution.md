1. The counter is at 70,000. Request A reserves 38,000: `INCRBY` makes it 108,000, over the limit, so A will roll back. Before A's `DECRBY` runs, request B (20,000 tokens) increments to 128,000 and is rejected too, although 70,000 + 20,000 fits. Under load these false rejections come in bursts. (The reverse, admitting too much, can't happen with this version, because every request checks its own result.)

2. and 3. A Lua script runs atomically in Redis: no other command runs between its `GET` and `INCRBY`.

```java
import java.util.List;
import redis.clients.jedis.Jedis;

public class AtomicReserve {

    // Increment only if the result stays within the limit; all of it runs atomically in Redis.
    static final String RESERVE = """
            local used = tonumber(redis.call('GET', KEYS[1]) or '0')
            local want = tonumber(ARGV[1])
            if used + want > tonumber(ARGV[2]) then
                return -1
            end
            redis.call('INCRBY', KEYS[1], want)
            redis.call('EXPIRE', KEYS[1], 120)
            return used + want
            """;

    static long reserve(Jedis redis, String key, long tokens, long limit) {
        Object result = redis.eval(RESERVE, List.of(key), List.of(Long.toString(tokens), Long.toString(limit)));
        return (Long) result;
    }

    public static void main(String[] args) {
        int port = Integer.parseInt(System.getenv().getOrDefault("REDIS_PORT", "6379"));
        try (var redis = new Jedis("localhost", port)) {
            String key = "w13:tpm:search:" + System.currentTimeMillis() / 60_000;
            for (int i = 1; i <= 3; i++) {
                long r = reserve(redis, key, 38_000, 100_000);
                System.out.println("request " + i + ": " + (r < 0 ? "rejected" : "admitted, counter " + r));
            }
            redis.del(key);
        }
    }
}
```

Run it (Jedis needs its dependencies on the classpath: `jedis`, `commons-pool2`, `slf4j-api`; see [Redis](info:redis)):

```
request 1: admitted, counter 38000
request 2: admitted, counter 76000
request 3: rejected
```

Rejected requests no longer touch the counter at all. In production, load the script once with `SCRIPT LOAD` and call it with `EVALSHA`, so each request sends a short hash instead of the script. Reconciliation (`INCRBY` with the difference) is a single command and is already atomic.
