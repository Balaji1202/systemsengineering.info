```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.ArrayList;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

public class DuplicateTest {
    public static void main(String[] args) throws Exception {
        String key = args.length > 0 ? args[0] : "order-77";
        var client = HttpClient.newHttpClient();
        var request = HttpRequest.newBuilder(URI.create("http://localhost:8080/jobs"))
                .header("Idempotency-Key", key)
                .POST(HttpRequest.BodyPublishers.ofString("{\"kind\":\"sleep\"}"))
                .build();

        var start = new CountDownLatch(1);
        var results = new ArrayList<Future<Integer>>();
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < 20; i++) {
                results.add(pool.submit(() -> {
                    start.await();                      // all 20 go at the same moment
                    return client.send(request, HttpResponse.BodyHandlers.discarding()).statusCode();
                }));
            }
            start.countDown();
        }                                               // close() waits for all tasks

        Map<Integer, Integer> counts = new TreeMap<>();
        for (var f : results) counts.merge(f.get(), 1, Integer::sum);
        System.out.println(counts);
    }
}
```

A run with a new key:

```
{200=19, 201=1}
```

and `SELECT count(*) FROM jobs WHERE idem_key = 'order-77'` returns `1`.

Exactly one request wins the insert. The other 19 inserts block on the unique index until the winner commits, then do nothing, and their follow-up `SELECT` finds the winner's row. The latch makes the requests start together; without it the test would mostly measure sequential requests and prove little.
