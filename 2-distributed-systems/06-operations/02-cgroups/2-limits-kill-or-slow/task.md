importance: 5

---

# Diagnose from the symptom

Three services run in containers. For each, say which limit is the likely cause, and the first number you'd look at to confirm it.

1. The `payments` service restarts a few times a day at random times. Its logs end mid-sentence, with no exception. The container's exit code is 137.
2. The `search` service has p99 latency of 900 ms in production and 80 ms on a developer laptop. Its CPU usage graph in production averages 30 percent of its limit.
3. The `reports` service logs `java.lang.OutOfMemoryError: Java heap space` and then keeps running, slowly.
