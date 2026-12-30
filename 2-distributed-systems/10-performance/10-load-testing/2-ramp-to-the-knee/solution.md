Prediction: each request holds a worker for a bit more than 10 ms; [Latency, throughput and queueing](info:latency-throughput-queueing) measured about 12.5 to 13 ms on a laptop. Four workers can complete at most `4 / 0.013 ≈ 310` requests per second. Below that, latency should stay near the service time and rise near 300; above it, the queue grows without limit.

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.util.*;
import java.util.concurrent.*;

public class Ramp {
    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress(8084), 4096);
        server.createContext("/", ex -> {
            try { Thread.sleep(10); } catch (InterruptedException e) { }
            ex.sendResponseHeaders(200, -1);
            ex.close();
        });
        var workers = Executors.newFixedThreadPool(4);
        server.setExecutor(workers);
        server.start();

        var client = HttpClient.newHttpClient();
        var req = HttpRequest.newBuilder(URI.create("http://localhost:8084/")).build();
        for (int rate : new int[] {100, 200, 250, 300, 350}) {
            var latencies = new ConcurrentLinkedQueue<Long>();
            long start = System.nanoTime(), interval = 1_000_000_000L / rate;
            int total = rate * 10;                                 // 10 seconds per step
            try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
                for (int i = 0; i < total; i++) {
                    long intended = start + i * interval;
                    long sleep = intended - System.nanoTime();
                    if (sleep > 0) Thread.sleep(sleep / 1_000_000, (int) (sleep % 1_000_000));
                    pool.submit(() -> {
                        client.send(req, HttpResponse.BodyHandlers.discarding());
                        latencies.add(System.nanoTime() - intended);
                        return null;
                    });
                }
            }
            Stats.print(rate + " req/s", latencies);
        }
        server.stop(0);
        workers.shutdown();
    }
}
```

`Stats` is the helper from the article. A typical run on a laptop:

```
100 req/s    1,000 requests | p50   17.9 ms | p90   19.7 ms | p99   20.9 ms | p99.9   51.9 ms | max   51.9 ms
200 req/s    2,000 requests | p50   16.4 ms | p90   17.2 ms | p99   17.6 ms | p99.9   18.2 ms | max   18.4 ms
250 req/s    2,500 requests | p50   14.0 ms | p90   16.8 ms | p99   17.4 ms | p99.9   23.6 ms | max   27.6 ms
300 req/s    3,000 requests | p50   15.1 ms | p90   21.2 ms | p99   28.1 ms | p99.9   33.0 ms | max   33.2 ms
350 req/s    3,500 requests | p50  413.0 ms | p90  449.6 ms | p99  478.5 ms | p99.9  495.5 ms | max  498.0 ms
```

(The first step includes JVM warm-up, so its tail is a little higher.) Up to 250 per second, latency is flat. At 300 the tail starts to bend: the p99 rose by half. At 350 the server is past its capacity, so the queue grows for the whole 10 seconds: each second adds about 40 requests that can't be served, and every later request waits behind them. Even the p50 is 400 ms, and it would keep growing with a longer step. There's no stable "latency at 350 per second", only a queue that grows until something breaks.

The knee for this server is between 250 and 300. To keep the p99 near the service time, you'd plan to run it at about 250 per second or below.
