```java
import com.github.benmanes.caffeine.cache.*;
import java.time.Duration;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

// 200 requests arrive at once for a product that isn't cached. Loading it takes 100 ms.
public class Stampede {
    static final AtomicInteger BACKEND_CALLS = new AtomicInteger();

    static String loadProduct(String id) throws InterruptedException {
        BACKEND_CALLS.incrementAndGet();
        Thread.sleep(100);                        // the expensive query
        return "product " + id;
    }

    public static void main(String[] args) throws Exception {
        Cache<String, String> naive = Caffeine.newBuilder().maximumSize(10_000)
            .expireAfterWrite(Duration.ofMinutes(5)).build();
        run("check, then load, then put", () -> {
            String v = naive.getIfPresent("42");
            if (v == null) {
                v = loadProduct("42");
                naive.put("42", v);
            }
            return v;
        });

        Cache<String, String> coalescing = Caffeine.newBuilder().maximumSize(10_000)
            .expireAfterWrite(Duration.ofMinutes(5)).build();
        run("cache.get(key, loader)", () -> coalescing.get("42", id -> {
            try { return loadProduct(id); } catch (InterruptedException e) { throw new RuntimeException(e); }
        }));
    }

    static void run(String name, Callable<String> request) throws Exception {
        BACKEND_CALLS.set(0);
        var start = new CountDownLatch(1);
        long t0;
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < 200; i++) {
                pool.submit(() -> { start.await(); return request.call(); });
            }
            t0 = System.nanoTime();
            start.countDown();                    // release all 200 at the same moment
        }
        System.out.printf("%-28s backend calls %3d, wall time %4d ms%n",
            name, BACKEND_CALLS.get(), (System.nanoTime() - t0) / 1_000_000);
    }
}
```

```
check, then load, then put   backend calls 200, wall time  116 ms
cache.get(key, loader)       backend calls   1, wall time  108 ms
```

The wall time is about the same: in both cases everyone waits about one load. The difference is the backend, which received 200 identical queries in the first case. With a real database already near its limit, those 200 queries would arrive together, queue, and slow down everything else.

The latch matters for the experiment: without it, the first virtual threads might finish the load before the last ones start, and the stampede would look smaller than it is in production, where the requests really do arrive together.

Coalescing works per instance. Ten instances each make one call, so the backend sees ten. For a shared cache like Redis, coalescing across instances needs a lock or a "loading" marker in Redis itself ([Caching patterns](info:caching-patterns)).
