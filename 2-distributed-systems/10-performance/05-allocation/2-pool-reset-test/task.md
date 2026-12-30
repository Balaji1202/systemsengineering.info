importance: 5

---

# Prove the pool returns clean buffers

Here's a small pool of large byte buffers:

```java
import java.util.Arrays;
import java.util.concurrent.ArrayBlockingQueue;

public class BufferPool {
    private final ArrayBlockingQueue<byte[]> free;
    private final int size;

    public BufferPool(int buffers, int size) {
        this.free = new ArrayBlockingQueue<>(buffers);
        this.size = size;
    }

    public byte[] acquire() {
        byte[] b = free.poll();
        return b != null ? b : new byte[size];      // pool empty: allocate, don't wait
    }

    public void release(byte[] b) {
        if (b.length != size) return;               // not ours
        Arrays.fill(b, (byte) 0);                   // the reset
        free.offer(b);                              // pool full: drop it, the GC will take it
    }
}
```

Write a test that fails if a buffer ever comes back holding the previous user's data. Then delete the `Arrays.fill` line and check that your test catches it.

A test that passes whether or not the reset is there is worse than no test. Make sure yours really exercises reuse.
