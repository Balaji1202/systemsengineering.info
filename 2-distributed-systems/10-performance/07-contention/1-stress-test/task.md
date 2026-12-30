importance: 5

---

# A test that catches the missing lock

Here is a recorder that counts events by key, with an option to leave out the lock:

```java
static class Counts {
    private final Map<Integer, Long> counts = new HashMap<>();
    private final boolean locked;
    Counts(boolean locked) { this.locked = locked; }
    void record(int key) {
        if (locked) { synchronized (this) { counts.merge(key, 1L, Long::sum); } }
        else counts.merge(key, 1L, Long::sum);
    }
    synchronized long total() { return counts.values().stream().mapToLong(Long::longValue).sum(); }
}
```

Write a stress test that runs 8 threads, each recording 200,000 events with random keys from 0 to 999, and checks that the total equals the number of events. Repeat it a few times. It must pass with the lock and fail without it.

Before running the unlocked version, predict how it will fail.
