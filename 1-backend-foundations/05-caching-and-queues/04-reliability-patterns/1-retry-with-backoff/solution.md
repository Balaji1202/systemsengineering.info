```java
import java.time.Duration;
import java.util.concurrent.Callable;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.Predicate;

public class Retry {
    static <T> T retryWithBackoff(Callable<T> call, Predicate<Exception> retryable,
                                  int maxAttempts, Duration base, Duration cap, Duration budget) throws Exception {
        long deadline = System.nanoTime() + budget.toNanos();
        for (int attempt = 1; ; attempt++) {
            try {
                return call.call();
            } catch (Exception e) {
                if (!retryable.test(e) || attempt >= maxAttempts) throw e;          // permanent, or out of attempts
                long ceiling = Math.min(cap.toMillis(), base.toMillis() << (attempt - 1));
                long sleep = ThreadLocalRandom.current().nextLong(ceiling + 1);     // full jitter: [0, ceiling]
                if (System.nanoTime() + sleep * 1_000_000 > deadline) throw e;      // would blow the time budget
                Thread.sleep(sleep);
            }
        }
    }

    static class Transient extends RuntimeException { Transient(String m) { super(m); } }

    public static void main(String[] args) {
        var calls = new AtomicInteger();
        int ok = 0, failed = 0;
        for (int i = 0; i < 100; i++) {
            try {
                retryWithBackoff(() -> {
                    calls.incrementAndGet();
                    if (ThreadLocalRandom.current().nextInt(100) < 70) throw new Transient("503");
                    return "ok";
                }, e -> e instanceof Transient, 5, Duration.ofMillis(10), Duration.ofMillis(200), Duration.ofSeconds(1));
                ok++;
            } catch (Exception e) {
                failed++;
            }
        }
        System.out.printf("succeeded %d, gave up %d, calls %d%n", ok, failed, calls.get());

        calls.set(0);
        try {
            retryWithBackoff(() -> { calls.incrementAndGet(); throw new IllegalArgumentException("400"); },
                    e -> e instanceof Transient, 5, Duration.ofMillis(10), Duration.ofMillis(200), Duration.ofSeconds(1));
        } catch (Exception e) {
            System.out.println("permanent error: " + e.getMessage() + " after " + calls.get() + " call");
        }
    }
}
```

A typical run:

```
succeeded 84, gave up 16, calls 278
permanent error: 400 after 1 call
```

The prediction: a call fails all 5 attempts with probability 0.7⁵ ≈ 0.17, so about 83 of 100 should succeed. The run agrees. Notice the cost, though: 278 calls for 100 operations. Against a dependency that's failing 70% of the time because it's overloaded, those extra calls make things worse, which is why real systems add a retry budget or a circuit breaker on top.

Details worth checking in your version:

- The first wait is `[0, base]`, not `[0, 2 * base]`: the shift uses `attempt - 1`.
- `base.toMillis() << (attempt - 1)` overflows for very large attempt counts. Here `maxAttempts` keeps it small; a library would clamp the exponent too.
- Restore the interrupt flag if you catch `InterruptedException` around the sleep; here it simply propagates, which is fine.
- The method never retries after the budget is gone, so a caller's deadline is respected.
