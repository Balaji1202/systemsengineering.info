The test reads the date twice: once when it creates `placedOn`, and again inside `canCancel`. If midnight passes between the two reads, the dates differ and the check fails. CI runners use UTC, so "shortly before midnight UTC" is exactly when that happens; a laptop in another time zone rarely runs tests at its own midnight. The code also has a hidden production question: *whose* midnight? `LocalDate.now()` uses the server's default time zone.

Inject a `java.time.Clock`. Production passes the system clock; tests pass a fixed one:

```java
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;

public class CancellationPolicy {
    private final Clock clock;

    public CancellationPolicy(Clock clock) {
        this.clock = clock;
    }

    public boolean canCancel(LocalDate placedOn) {
        return placedOn.equals(LocalDate.now(clock));
    }

    public static void main(String[] args) {
        var clock = Clock.fixed(Instant.parse("2026-03-14T23:59:59Z"), ZoneId.of("UTC"));
        var policy = new CancellationPolicy(clock);

        check(policy.canCancel(LocalDate.of(2026, 3, 14)), "placed today can be cancelled");
        check(!policy.canCancel(LocalDate.of(2026, 3, 13)), "placed yesterday cannot be cancelled");
        System.out.println("all checks passed");
    }

    static void check(boolean condition, String name) {
        if (!condition) throw new AssertionError(name);
    }
}
```

```
all checks passed
```

The fixed instant is one second before midnight on purpose: the edge that used to be flaky is now a deterministic case. In production, construct it with `Clock.system(ZoneId.of("Europe/Berlin"))` (or whatever time zone the business rule means), which also makes that decision explicit.
