importance: 4

---

# The loop that took no time

This program times the same loop twice. The only difference is that `discarded` never uses its result:

```java
public class DeadCode {
    static long sink;

    static long used(int n) {
        long total = 0;
        for (int i = 1; i <= n; i++) total += (i * 31L) ^ (i >>> 3);
        return total;
    }

    static void discarded(int n) {
        long total = 0;
        for (int i = 1; i <= n; i++) total += (i * 31L) ^ (i >>> 3);   // total is never used
    }

    public static void main(String[] args) {
        for (int round = 0; round < 5; round++) {
            long t0 = System.nanoTime();
            for (int r = 0; r < 1_000; r++) sink += used(100_000);
            long t1 = System.nanoTime();
            for (int r = 0; r < 1_000; r++) discarded(100_000);
            long t2 = System.nanoTime();
            System.out.printf("round %d: used %.3f ns per item, discarded %.3f ns per item%n",
                round, (t1 - t0) / 1e8, (t2 - t1) / 1e8);
        }
    }
}
```

Predict what it prints, then run it. Explain the result, and say how a benchmark harness protects you from it.
