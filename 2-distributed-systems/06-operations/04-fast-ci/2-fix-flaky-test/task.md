importance: 4

---

# The test that fails at night

This code decides whether an order may still be cancelled: orders can be cancelled on the day they were placed.

```java
import java.time.LocalDate;

public class CancellationPolicy {
    public boolean canCancel(LocalDate placedOn) {
        return placedOn.equals(LocalDate.now());
    }
}
```

Its test passes on every laptop, but fails in CI a few times a week, always on runs that start shortly before midnight UTC:

```java
var policy = new CancellationPolicy();
var placedOn = LocalDate.now();
// ... the test creates an order, which takes a moment ...
assert policy.canCancel(placedOn);
```

Explain the failure, then change `CancellationPolicy` so it can be tested deterministically, and write a check that proves "placed today: yes, placed yesterday: no" at a fixed instant. A `main` method with `if` checks is fine; no test framework needed.
