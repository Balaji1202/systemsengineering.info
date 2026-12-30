A `LinkedHashMap` keyed by run does it: `put` on an existing key replaces the value and keeps the key's place in line.

```java
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;

// Keeps only the newest message per key, in the order keys first became pending.
final class LatestQueue {
    private final LinkedHashMap<String, byte[]> pending = new LinkedHashMap<>();
    long replaced;

    synchronized void offer(String key, byte[] frame) {
        if (pending.put(key, frame) != null) replaced++;   // an older, unsent value is overwritten
        notifyAll();
    }

    synchronized byte[] take() throws InterruptedException {
        while (pending.isEmpty()) wait();
        Iterator<Map.Entry<String, byte[]>> it = pending.entrySet().iterator();
        byte[] frame = it.next().getValue();
        it.remove();
        return frame;
    }

    synchronized int size() { return pending.size(); }

    public static void main(String[] args) throws Exception {
        var queue = new LatestQueue();
        for (int step = 1; step <= 500; step++) {
            queue.offer("run-42", ("{\"run\":42,\"step\":" + step + "}").getBytes());
            queue.offer("run-43", ("{\"run\":43,\"step\":" + step + "}").getBytes());
        }
        System.out.println("waiting: " + queue.size() + ", replaced: " + queue.replaced);
        System.out.println(new String(queue.take()));
        System.out.println(new String(queue.take()));
    }
}
```

```
waiting: 2, replaced: 998
{"run":42,"step":500}
{"run":43,"step":500}
```

The queue is bounded by the number of keys, not by time or by how slow the client is, and what the client receives is always the freshest state. Drop-oldest also bounds memory, but with 100 slots and a busy run it can fill up with stale steps of one run and drop the only update for another.

For chat, every message is its own piece of content: "see you at 5" doesn't replace "running late". Coalescing would silently delete messages. Ordered streams where each message matters need the disconnect-and-resume policy instead.
