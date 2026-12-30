The key is `offer()` instead of `put()`: `offer()` returns `false` immediately when the queue is full, where `put()` would block the request thread until the backend recovers.

```java
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.atomic.AtomicLong;
import java.util.regex.Pattern;

public class NonBlockingShipper {
    record LogLine(String level, String message) {}

    private static final Pattern SECRET =
            Pattern.compile("(password|token|api_key)=[^\\s&]+", Pattern.CASE_INSENSITIVE);

    private final ArrayBlockingQueue<LogLine> buffer;
    private final AtomicLong droppedDebug = new AtomicLong(), droppedOther = new AtomicLong();
    private final AtomicLong shipped = new AtomicLong();
    private volatile boolean downstreamUp = true;

    NonBlockingShipper(int capacity) { buffer = new ArrayBlockingQueue<>(capacity); }

    // Called on the application's request path: must never wait.
    void log(String level, String message) {
        if (level.equals("debug") && buffer.remainingCapacity() < buffer.size()) {
            droppedDebug.incrementAndGet();               // over half full: shed debug first
            return;
        }
        var line = new LogLine(level, redact(message));
        if (!buffer.offer(line)) {                        // offer() never blocks
            (level.equals("debug") ? droppedDebug : droppedOther).incrementAndGet();
        }
    }

    static String redact(String message) {
        return SECRET.matcher(message).replaceAll("$1=[REDACTED]");
    }

    // The shipper thread: sends batches while the downstream is up.
    void runShipper() {
        List<LogLine> batch = new ArrayList<>();
        while (!Thread.currentThread().isInterrupted()) {
            try {
                if (!downstreamUp) { Thread.sleep(50); continue; }   // backend down: wait, keep buffer
                batch.add(buffer.take());
                buffer.drainTo(batch, 499);
                Thread.sleep(2);                                     // pretend to send the batch
                shipped.addAndGet(batch.size());
                batch.clear();
            } catch (InterruptedException e) {
                return;
            }
        }
    }

    public static void main(String[] args) throws Exception {
        var shipper = new NonBlockingShipper(10_000);
        Thread.ofPlatform().daemon().start(shipper::runShipper);

        long worstCallNanos = 0, slowCalls = 0, calls = 0;
        for (int second = 0; second < 6; second++) {
            shipper.downstreamUp = second < 2 || second >= 4;        // backend down in seconds 2-3
            long end = System.nanoTime() + 1_000_000_000L;
            int n = 0;
            while (System.nanoTime() < end) {
                long t0 = System.nanoTime();
                shipper.log(n % 10 == 0 ? "info" : "debug",
                        "GET /orders?id=" + n + "&token=abc" + n + " took 12ms");
                long took = System.nanoTime() - t0;
                worstCallNanos = Math.max(worstCallNanos, took);
                if (took > 100_000) slowCalls++;
                calls++;
                n++;
                if (n % 50 == 0) Thread.sleep(1);                    // about 40,000 lines/s
            }
            System.out.printf("second %d: downstream %-4s buffered %,6d  shipped %,8d  dropped debug %,7d other %,6d%n",
                    second, shipper.downstreamUp ? "up" : "DOWN", shipper.buffer.size(), shipper.shipped.get(),
                    shipper.droppedDebug.get(), shipper.droppedOther.get());
        }
        System.out.printf("log() calls: %,d; over 0.1 ms: %d; slowest: %.3f ms%n",
                calls, slowCalls, worstCallNanos / 1e6);
        System.out.println(redact("login failed for maya password=hunter2"));
    }
}
```

A typical run on a laptop:

```
second 0: downstream up   buffered     50  shipped   38,400  dropped debug       0 other      0
second 1: downstream up   buffered     50  shipped   75,600  dropped debug       0 other      0
second 2: downstream DOWN buffered  8,405  shipped   75,750  dropped debug  30,645 other      0
second 3: downstream DOWN buffered 10,000  shipped   75,750  dropped debug  66,150 other  2,350
second 4: downstream up   buffered     31  shipped  123,050  dropped debug  67,410 other  2,390
second 5: downstream up   buffered      0  shipped  160,481  dropped debug  67,410 other  2,390
log() calls: 230,381; over 0.1 ms: 18; slowest: 1.996 ms
login failed for maya password=[REDACTED]
```

What the run shows:

- While the backend was down, the buffer filled to its limit and stayed there; memory use was bounded the whole time.
- Debug lines were shed first, as soon as the buffer passed half full. `info` lines were dropped only once the buffer was completely full in second 3, and far fewer of them (2,390 vs. 67,410).
- When the backend returned, the buffer drained within a fraction of a second, and nothing after that was lost.
- Out of about 230,000 calls, 18 took longer than 0.1 ms, and the slowest took 2 ms. Those are JIT compilations and GC pauses, which hit any code; none of them waited on the backend. With `put()` instead of `offer()`, every call during seconds 2 and 3 would have blocked for as long as the outage lasted.

In production you'd add a bounded spill file on local disk before dropping, export the dropped counts as metrics, and alert when they're nonzero for long.
