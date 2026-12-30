importance: 4

---

# The CPU profile that looked fine

A service handles 8 concurrent requests on an 8-core machine, but its throughput is barely higher than with 1 request at a time. You take a 5-second JFR recording with `settings=profile` under load:

- `jfr view hot-methods` shows SHA-256 internals and the request parsing code at the top, all expected.
- `jfr summary` shows 480 `jdk.ExecutionSample` events.
- `jfr view contention-by-site` shows one line: 29 events, average 14 ms, in `EventRecorder.record`.

1. What does the sample count tell you?
2. Why does the contention view show only 29 events, and does that mean the lock is a minor problem?
3. What would you do next, and what fix would you look for in `EventRecorder.record`?
