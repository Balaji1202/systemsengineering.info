Here the breaker sits next to the backoff and classification from the article:

```java
import java.time.Duration;
import java.util.concurrent.ThreadLocalRandom;

public class DeliveryPolicy {
    static final int MAX_ATTEMPTS = 12;
    static final Duration BASE = Duration.ofSeconds(30);
    static final Duration CAP = Duration.ofHours(6);

    // Exponential backoff with full jitter: a random delay in [0, min(cap, base * 2^n)].
    static Duration backoff(int attempt) {
        long ceiling = Math.min(CAP.toMillis(), BASE.toMillis() << Math.min(attempt, 20));
        return Duration.ofMillis(ThreadLocalRandom.current().nextLong(ceiling + 1));
    }

    enum Outcome { DELIVERED, RETRY, GIVE_UP }

    static Outcome classify(int status) {     // 0 = no response (timeout, connection refused)
        if (status >= 200 && status < 300) return Outcome.DELIVERED;
        if (status == 0 || status == 408 || status == 429 || status >= 500) return Outcome.RETRY;
        return Outcome.GIVE_UP;   // other 4xx: their endpoint rejects this event; retrying won't help
    }

    // One per endpoint. Closed: deliver. Open: don't call until the pause ends.
    static class EndpointBreaker {
        private final int threshold;
        private final Duration pause;
        private int consecutiveFailures;
        private long openUntil;

        EndpointBreaker(int threshold, Duration pause) { this.threshold = threshold; this.pause = pause; }

        synchronized boolean allow(long nowMillis) { return nowMillis >= openUntil; }

        synchronized void record(boolean success, long nowMillis) {
            if (success) { consecutiveFailures = 0; return; }
            if (++consecutiveFailures >= threshold) {
                openUntil = nowMillis + pause.toMillis();    // after the pause, one call probes
                consecutiveFailures = threshold - 1;          // a single failed probe re-opens it
            }
        }
    }

    public static void main(String[] args) {
        for (int attempt = 0; attempt < 6; attempt++) {
            System.out.printf("attempt %d: wait up to %s, this time %s%n", attempt + 1,
                    Duration.ofMillis(Math.min(CAP.toMillis(), BASE.toMillis() << attempt)),
                    backoff(attempt).withNanos(0));
        }
        System.out.println("503 -> " + classify(503) + ", 410 -> " + classify(410) + ", 204 -> " + classify(204));

        var breaker = new EndpointBreaker(5, Duration.ofMinutes(10));
        long t = 0;
        for (int i = 1; i <= 6; i++) {
            if (breaker.allow(t)) { breaker.record(false, t); System.out.println("call " + i + ": failed"); }
            else System.out.println("call " + i + ": skipped, endpoint paused");
        }
        t += Duration.ofMinutes(10).toMillis();
        System.out.println("after 10 min, allowed: " + breaker.allow(t));
    }
}
```

A typical run (the waits are random):

```
attempt 1: wait up to PT30S, this time PT9S
attempt 2: wait up to PT1M, this time PT14S
attempt 3: wait up to PT2M, this time PT1M51S
attempt 4: wait up to PT4M, this time PT1M34S
attempt 5: wait up to PT8M, this time PT3M23S
attempt 6: wait up to PT16M, this time PT9M33S
503 -> RETRY, 410 -> GIVE_UP, 204 -> DELIVERED
call 1: failed
call 2: failed
call 3: failed
call 4: failed
call 5: failed
call 6: skipped, endpoint paused
after 10 min, allowed: true
```

After the pause, the failure count is one short of the threshold, so a single failed probe opens the breaker again, while a success resets it to zero.

Deliveries for an open endpoint **wait**: they stay `pending` and their `next_attempt_at` moves to the end of the pause. They aren't counted as failed attempts (the endpoint wasn't tried) and they aren't dropped. Workers skip the endpoint and spend their time on healthy ones, which is the whole point.

With several delivery workers on several machines, the breaker state must be shared: a row per endpoint in Postgres (`consecutive_failures`, `paused_until`) or a Redis key works. An in-memory breaker per worker is a reasonable start; each worker then learns separately that the endpoint is down, which costs a few extra timeouts but stays correct.

Finally, a breaker that keeps opening for days should **disable** the endpoint, notify the customer, and show the reason in the delivery log. Re-enabling it resends the pending deliveries in order.
