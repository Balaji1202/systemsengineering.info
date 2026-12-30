importance: 4

---

# A canary gate

Write `CanaryGate.java` with a method that decides what to do after each 5-minute canary step:

```java
enum Decision { PROMOTE, WAIT, ROLL_BACK }

static Decision decide(long baselineRequests, long baselineErrors,
                       long canaryRequests, long canaryErrors)
```

Rules:

- With fewer than 500 canary requests, there isn't enough evidence: `WAIT`.
- If the canary's error ratio is more than twice the baseline's **and** more than 0.1 percentage points above it, `ROLL_BACK`. (The second condition stops a baseline of 0.01% from making 0.03% look like a disaster.)
- Otherwise `PROMOTE`.

Check these cases: baseline 100,000/300, canary 400/12; baseline 100,000/300, canary 5,000/16; baseline 100,000/300, canary 5,000/60; baseline 100,000/10, canary 5,000/2.
