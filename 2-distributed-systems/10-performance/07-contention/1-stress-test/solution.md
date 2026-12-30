```java
import java.util.*;
import java.util.concurrent.*;

public class LostUpdates {
    static class Counts {                       // from the task
        private final Map<Integer, Long> counts = new HashMap<>();
        private final boolean locked;
        Counts(boolean locked) { this.locked = locked; }
        void record(int key) {
            if (locked) { synchronized (this) { counts.merge(key, 1L, Long::sum); } }
            else counts.merge(key, 1L, Long::sum);
        }
        synchronized long total() { return counts.values().stream().mapToLong(Long::longValue).sum(); }
    }

    public static void main(String[] args) throws Exception {
        boolean locked = args.length > 0 && args[0].equals("locked");
        int threads = 8, perThread = 200_000, rounds = 5;
        for (int round = 1; round <= rounds; round++) {
            var counts = new Counts(locked);
            var start = new CountDownLatch(1);
            var futures = new ArrayList<Future<?>>();
            try (var pool = Executors.newFixedThreadPool(threads)) {
                for (int t = 0; t < threads; t++) {
                    futures.add(pool.submit(() -> {
                        start.await();                                     // all threads start together
                        var rnd = ThreadLocalRandom.current();
                        for (int i = 0; i < perThread; i++) counts.record(rnd.nextInt(1_000));
                        return null;
                    }));
                }
                start.countDown();
            }                                                              // close() waits for all tasks
            int failed = 0;
            for (var f : futures) {
                try { f.get(); } catch (ExecutionException e) { failed++; System.out.println("  thread failed: " + e.getCause()); }
            }
            long expected = (long) threads * perThread, actual = counts.total();
            System.out.printf("round %d: expected %,d, recorded %,d%s%n", round, expected, actual,
                actual == expected && failed == 0 ? "" : "  <-- WRONG");
        }
    }
}
```

With the lock, every round is exact:

```
round 1: expected 1,600,000, recorded 1,600,000
...
round 5: expected 1,600,000, recorded 1,600,000
```

Without it, a typical run shows two different failures:

```
  thread failed: java.util.ConcurrentModificationException
  (7 times)
round 1: expected 1,600,000, recorded 200,098  <-- WRONG
...
round 4: expected 1,600,000, recorded 1,569,264  <-- WRONG
round 5: expected 1,600,000, recorded 1,574,102  <-- WRONG
```

- In rounds 1–3, `HashMap.merge` detected that another thread changed the map's structure during its call (while new keys were being added) and threw `ConcurrentModificationException`. Seven of the eight threads died, and the one survivor recorded about 200,000 events.
- In rounds 4 and 5, no exception was thrown, but about 30,000 increments vanished: two threads read the same old count, both added one, and one write overwrote the other. This is the dangerous kind: no error, just wrong numbers.

Three details make the test trustworthy:

- **Check the futures.** An exception inside a task submitted to an executor is stored in its `Future` and never printed. Without `f.get()`, rounds 1–3 would just look like lost updates, and you'd miss the crash.
- **Start all threads together** with the latch, so they actually overlap. Otherwise the first thread may finish before the last one starts.
- **Repeat.** A race may not show up in one round. Several rounds of many operations make it overwhelmingly likely to show if it exists. (It's still not a proof; for memory-model questions the OpenJDK project's jcstress harness tests specific interleavings.)
