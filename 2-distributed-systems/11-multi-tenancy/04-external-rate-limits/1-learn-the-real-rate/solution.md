This is **additive increase, multiplicative decrease** (AIMD), the same idea TCP uses for congestion control: back off hard when the other side says "too much", creep back up while things work.

Make `perSecond` mutable, remember the maximum, and add two methods to `TokenBucket`:

```java
static class TokenBucket {
    final double capacity, maxPerSecond;
    double perSecond;
    double tokens;
    long last, pausedUntil;

    TokenBucket(double capacity, double perSecond) {
        this.capacity = capacity; this.perSecond = perSecond; this.maxPerSecond = perSecond;
        this.tokens = capacity;
    }
    // ready(), take() and pause() as before

    // Additive increase, multiplicative decrease: back off hard, recover slowly.
    void throttled() { perSecond = Math.max(0.2, perSecond / 2); }
    void succeeded() { perSecond = Math.min(maxPerSecond, perSecond + 0.05); }
}
```

Call them from the loop:

```java
if (provider.status(call.tenant(), now) == 429) {
    throttled.merge(call.tenant(), 1, Integer::sum);
    perTenant.get(call.tenant()).pause(now + 1000);   // honor Retry-After for this tenant only
    perTenant.get(call.tenant()).throttled();
    if (fair) queues.get(call.tenant()).addFirst(call); else fifoQueue.addFirst(call);
} else {
    perTenant.get(tenant).succeeded();
    boolean last = fair ? queues.get(tenant).isEmpty()
                        : fifoQueue.stream().noneMatch(c -> c.tenant().equals(tenant));
    if (last) doneAt.put(tenant, now);
}
```

The output:

```
FIFO:
  acme     done at 101.7 s, 429s: 0
  globex   done at 103.0 s, 429s: 0
  initech  done at 117.2 s, 429s: 3
fair:
  acme     done at 101.7 s, 429s: 0
  globex   done at   1.4 s, 429s: 0
  initech  done at  14.1 s, 429s: 3
```

Initech's 429s drop from 9 to 3, and its ten calls take 14.1 seconds instead of 12.1. In this simulation the provider's only penalty for a 429 is a one-second pause, so hammering and pausing happened to be faster. Real providers are less forgiving: each 429 still used a token of your app-wide budget that another tenant could have used, some providers lengthen the penalty or flag apps that keep exceeding limits, and every 429 is noise in your metrics. Slightly slower and well-behaved is the better default.

Two refinements for a real system: persist the learned rate per key (in Redis next to the bucket), so a restart doesn't relearn it with a burst of 429s; and let it drift back toward the documented maximum over hours, because the tenant may upgrade their plan.
