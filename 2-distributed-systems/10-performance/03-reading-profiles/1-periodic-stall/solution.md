Build the new table without holding anything, then publish it with a single write to a `volatile` field. Readers read the field once and use whatever table they got:

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.util.concurrent.Executors;

public class FixedServer {
    static volatile long[] prices = new long[1_000];

    public static void main(String[] args) throws Exception {
        Thread.ofPlatform().daemon().start(() -> {
            while (true) {
                sleep(3_000);
                long[] fresh = new long[1_000];   // build the new table...
                sleep(500);                       // ...taking as long as it likes
                prices = fresh;                   // then swap: readers never wait
            }
        });
        var server = HttpServer.create(new InetSocketAddress(8082), 128);
        server.createContext("/price", ex -> {
            long total = work();
            long[] table = prices;                // read the current table once
            total += table[(int) (total & 1023)];
            byte[] body = Long.toString(total).getBytes();
            ex.sendResponseHeaders(200, body.length);
            try (var out = ex.getResponseBody()) { out.write(body); }
        });
        server.setExecutor(Executors.newFixedThreadPool(8));
        server.start();
    }
    static long work() {                         // about a millisecond of CPU, as before
        long x = 0;
        for (int i = 0; i < 300_000; i++) x += Long.numberOfTrailingZeros(x * 31 + i);
        return x;
    }

    static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { throw new RuntimeException(e); }
    }
}
```

With the same 8-client load, a typical run on a laptop:

```
requests 131747 | 8783 req/s | p50 0.9 ms | p99 1.6 ms | p99.9 2.5 ms | max 11.5 ms | over 100 ms 0
```

The maximum fell from 581 ms to 11.5 ms, and `jfr view contention-by-site` on a recording of this version shows no entries.

`volatile` matters: it guarantees that a reader sees the fully built array once it sees the new reference. The swap is safe because nobody modifies a table after it's published. If writers modified the shared array in place, readers could see half-updated data.
