Replace `acquire()` with `tryAcquire` and a timeout:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.concurrent.Executors;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

public class FailFast {
    public static void main(String[] args) throws Exception {
        var pool = new Semaphore(2);
        var client = HttpClient.newHttpClient();
        var request = HttpRequest.newBuilder(URI.create("http://localhost:8080/")).build();
        var served = new AtomicInteger();
        var rejected = new AtomicInteger();

        long start = System.nanoTime();
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < 20; i++) {
                executor.submit(() -> {
                    if (!pool.tryAcquire(1, TimeUnit.SECONDS)) {   // acquire timeout
                        rejected.incrementAndGet();               // fail fast: e.g. answer 503
                        return null;
                    }
                    try {
                        client.send(request, HttpResponse.BodyHandlers.discarding());
                        served.incrementAndGet();
                    } finally {
                        pool.release();
                    }
                    return null;
                });
            }
        }
        System.out.printf("served %d, rejected %d, in %d ms%n",
                served.get(), rejected.get(), (System.nanoTime() - start) / 1_000_000);
    }
}
```

```
served 4, rejected 16, in 1101 ms
```

In one second, two rounds of two requests got through; the other 16 gave up.

Failing fast keeps latency bounded and gives the caller information it can act on: retry later, show a message, or try another instance. Waiting without limit makes every request slow, holds threads and memory for requests whose users have probably given up, and the timeouts and retries that follow add even more load. HikariCP's `connectionTimeout` is exactly this setting for database connections.
