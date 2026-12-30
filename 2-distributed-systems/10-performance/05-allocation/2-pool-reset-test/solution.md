```java
// Proves that a released buffer comes back without the previous user's bytes.
public class BufferPoolTest {
    public static void main(String[] args) {
        var pool = new BufferPool(1, 64 * 1024);
        byte[] first = pool.acquire();
        java.util.Arrays.fill(first, (byte) 'X');          // "request A" writes its data
        pool.release(first);

        byte[] second = pool.acquire();
        if (second != first) throw new AssertionError("test is not exercising reuse");
        for (int i = 0; i < second.length; i++) {
            if (second[i] != 0) throw new AssertionError("byte " + i + " still holds request A's data");
        }
        System.out.println("OK: reused buffer is clean");
    }
}
```

With the reset:

```
OK: reused buffer is clean
```

With the `Arrays.fill` line removed:

```
Exception in thread "main" java.lang.AssertionError: byte 0 still holds request A's data
	at BufferPoolTest.main(BufferPoolTest.java:12)
```

The important line is `second != first`. If the pool allocated a fresh array instead of reusing (for example, because the test released to a full pool, or the pool's capacity was 0), the new array is all zeros and the test passes for the wrong reason. Checking identity makes the test fail loudly if it stops testing what it claims.

Fill the *whole* buffer with a marker, not one byte: a reset that clears only the part the last request used, a common shortcut, passes a one-byte test. In a real project this belongs in your JUnit suite (see java.info's [testing with JUnit](https://balaji1202.github.io/java.info/testing-junit.html)) and runs on every build, since the bug it catches leaks one user's data to another.
