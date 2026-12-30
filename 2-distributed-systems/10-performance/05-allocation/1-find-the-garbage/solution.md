```java
import java.lang.management.ManagementFactory;
import java.util.*;

public class Render {
    record Order(long id, String customer, long cents) {}
    static final List<Order> ORDERS = new ArrayList<>();
    static {
        var rnd = new Random(7);
        for (int i = 0; i < 500; i++) ORDERS.add(new Order(i, "customer-" + rnd.nextInt(1000), rnd.nextLong(100, 1_000_000)));
    }
    static long sink;

    static String slow(List<Order> orders) {
        String out = "";
        for (Order o : orders) {
            out += String.format("%d,%s,%d.%02d%n", o.id(), o.customer(), o.cents() / 100, o.cents() % 100);
        }
        return out;
    }

    static String builderOnly(List<Order> orders) {       // fixes +=, keeps String.format
        var sb = new StringBuilder(orders.size() * 32);
        for (Order o : orders) {
            sb.append(String.format("%d,%s,%d.%02d%n", o.id(), o.customer(), o.cents() / 100, o.cents() % 100));
        }
        return sb.toString();
    }

    static String fast(List<Order> orders) {              // fixes both
        var sb = new StringBuilder(orders.size() * 32);
        for (Order o : orders) {
            long cents = o.cents() % 100;
            sb.append(o.id()).append(',').append(o.customer()).append(',')
              .append(o.cents() / 100).append('.').append(cents < 10 ? "0" : "").append(cents)
              .append(System.lineSeparator());
        }
        return sb.toString();
    }

    static String render(String v) {
        return switch (v) { case "slow" -> slow(ORDERS); case "builderOnly" -> builderOnly(ORDERS); default -> fast(ORDERS); };
    }

    public static void main(String[] args) {
        if (!slow(ORDERS).equals(fast(ORDERS))) throw new AssertionError("outputs differ");
        var mx = (com.sun.management.ThreadMXBean) ManagementFactory.getThreadMXBean();
        long id = Thread.currentThread().threadId();
        for (String v : List.of("slow", "builderOnly", "fast")) {
            for (int i = 0; i < 5_000; i++) sink += render(v).length();          // warm up
            long b0 = mx.getThreadAllocatedBytes(id), t0 = System.nanoTime();
            for (int i = 0; i < 5_000; i++) sink += render(v).length();
            long ns = System.nanoTime() - t0, bytes = mx.getThreadAllocatedBytes(id) - b0;
            System.out.printf("%s: %,10.0f B/call %7.1f us/call%n", v, bytes / 5_000.0, ns / 5_000.0 / 1e3);
        }
    }
}
```

A typical run on a 10-core laptop:

```
slow:  3,557,088 B/call   156.5 us/call
builderOnly:    506,192 B/call   113.7 us/call
fast:     28,344 B/call     9.3 us/call
```

- `+=` is the bigger source of **garbage**: removing it takes 3.5 MB down to 0.5 MB per call, because every iteration copied the whole string built so far.
- `String.format` is the bigger source of **time**: with it still in place, the method takes about 95–115 µs across runs; without it, 9 µs. Its 500 parses of the format string cost far more CPU than its garbage suggests.

Fixing both gives 125 times less garbage and a 17 times faster method. The equality check before measuring isn't optional: `%02d` pads the cents and `%n` is the platform's line separator, and a hand-written version that forgets either is fast and wrong.
