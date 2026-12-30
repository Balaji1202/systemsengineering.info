A `Semaphore` per tenant, with `tryAcquire` so callers are refused rather than queued:

```java
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import java.util.concurrent.Semaphore;
import java.util.concurrent.atomic.AtomicInteger;

public class TenantLimiter {
    private final int perTenant;
    private final Map<String, Semaphore> slots = new ConcurrentHashMap<>();

    TenantLimiter(int perTenant) { this.perTenant = perTenant; }

    // returns false immediately when the tenant is at its limit: the caller answers 429
    boolean tryRun(String tenant, Runnable sandboxRun) {
        Semaphore s = slots.computeIfAbsent(tenant, t -> new Semaphore(perTenant));
        if (!s.tryAcquire()) return false;
        try {
            sandboxRun.run();
            return true;
        } finally {
            s.release();
        }
    }

    public static void main(String[] args) throws Exception {
        var limiter = new TenantLimiter(3);
        AtomicInteger running = new AtomicInteger(), peak = new AtomicInteger();
        AtomicInteger accepted = new AtomicInteger(), rejected = new AtomicInteger();
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < 50; i++) {
                pool.submit(() -> {
                    boolean ok = limiter.tryRun("acme", () -> {
                        peak.accumulateAndGet(running.incrementAndGet(), Math::max);
                        try { Thread.sleep(100); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                        running.decrementAndGet();
                    });
                    (ok ? accepted : rejected).incrementAndGet();
                });
                Thread.sleep(5);                     // 50 requests over about a quarter of a second
            }
        }
        System.out.println("accepted " + accepted + ", rejected " + rejected + ", peak concurrency " + peak);
        System.out.println("other tenant still served: " + limiter.tryRun("globex", () -> {}));
    }
}
```

```
accepted 11, rejected 39, peak concurrency 3
other tenant still served: true
```

The peak never exceeded three, and a second tenant was unaffected. The accepted/rejected split depends on timing and will vary between runs.

Refusing instead of queuing is deliberate: a queue per tenant hides overload and makes latency unpredictable, while a fast `429` with `Retry-After` lets the client back off. In a platform with several supervisor hosts, the counter has to be shared (a Redis counter with expiry, or the scheduler that places runs), and you'd add a start-rate limit too, as in [rate limiting](info:rate-limiting). Don't forget the `finally`: a run that throws must still give its slot back, or the tenant is locked out for good.
