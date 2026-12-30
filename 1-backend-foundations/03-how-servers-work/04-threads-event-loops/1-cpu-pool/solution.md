Submit the CPU work to a fixed pool of platform threads and wait for it. Waiting on a `Future` is blocking that a virtual thread handles well: it parks and gives its carrier back.

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class CpuPoolServer {
    // A small, fixed pool of platform threads for CPU work.
    static final ExecutorService cpuPool = Executors.newFixedThreadPool(
            Math.max(1, Runtime.getRuntime().availableProcessors() / 2));

    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress(3000), 100);
        server.createContext("/report", exchange -> {
            try {
                cpuPool.submit(() -> burn(3000)).get();     // the virtual thread parks here, freeing its carrier
            } catch (Exception e) {
                exchange.sendResponseHeaders(500, -1);
                exchange.close();
                return;
            }
            reply(exchange, "report done\n");
        });
        server.createContext("/health", exchange -> reply(exchange, "ok\n"));
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println("listening on 3000");
    }

    static void burn(long ms) {
        long end = System.nanoTime() + ms * 1_000_000;
        while (System.nanoTime() < end) { }
    }

    static void reply(HttpExchange exchange, String text) throws IOException {
        byte[] body = text.getBytes();
        exchange.sendResponseHeaders(200, body.length);
        try (var out = exchange.getResponseBody()) {
            out.write(body);
        }
    }
}
```

Measured on the same 10-core container:

```bash
time (for i in $(seq 10); do curl -s -o /dev/null localhost:3000/report & done
      sleep 0.5; time curl -s localhost:3000/health; wait)
```

```
ok

real	0m0.057s      # /health
real	0m6.040s      # all ten reports
```

`/health` answers at once again. The trade: with only 5 threads for CPU work, ten 3-second reports run in two rounds and the last ones finish after 6 seconds instead of 3. You limited how much of the machine reports may take, so everything else stays responsive. In a real service you'd also bound the pool's queue and answer `503` when it's full, rather than letting reports pile up.
