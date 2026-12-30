Prediction: the waterfall costs three round trips, `3 × 85 ≈ 255 ms` plus overhead. The aggregated endpoint costs one round trip, about 85 ms, if its handler can gather the same data in about the same 5 ms (it's next to the database, where each query is a fraction of a millisecond away, not 80 ms).

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.util.concurrent.Executors;

// Simulates a mobile client 80 ms (round trip) away from the API.
// The "server" adds the 80 ms to every response; the handler itself takes 5 ms.
public class Waterfall {
    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress(8087), 128);
        for (String path : new String[] {"/me", "/orders", "/order-items", "/order-screen"}) {
            server.createContext(path, ex -> {
                try { Thread.sleep(80 + 5); } catch (InterruptedException e) { }   // network + work
                byte[] body = ("{\"path\":\"" + ex.getRequestURI().getPath() + "\"}").getBytes();
                ex.sendResponseHeaders(200, body.length);
                try (var out = ex.getResponseBody()) { out.write(body); }
            });
        }
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();

        var client = HttpClient.newHttpClient();
        get(client, "/me");                                  // warm up the connection
        for (int run = 0; run < 3; run++) {
            long t0 = System.nanoTime();
            get(client, "/me");                              // need the user id...
            get(client, "/orders");                          // ...to get their orders...
            get(client, "/order-items");                     // ...to get the first order's items
            long waterfall = System.nanoTime() - t0;

            t0 = System.nanoTime();
            get(client, "/order-screen");                    // one endpoint shaped for the screen
            long aggregated = System.nanoTime() - t0;
            System.out.printf("waterfall %3d ms | aggregated %3d ms%n", waterfall / 1_000_000, aggregated / 1_000_000);
        }
        server.stop(0);
    }

    static String get(HttpClient client, String path) throws Exception {
        var req = HttpRequest.newBuilder(URI.create("http://localhost:8087" + path)).build();
        return client.send(req, HttpResponse.BodyHandlers.ofString()).body();
    }
}
```

```
waterfall 272 ms | aggregated  96 ms
waterfall 274 ms | aggregated  91 ms
waterfall 272 ms | aggregated  97 ms
```

The waterfall is almost three times slower, and the difference grows with the round-trip time: on a slow 3G link with 300 ms round trips, it would be close to a second against 300 ms.

Throttling in DevTools gives the same picture for a real page: the network panel shows the three requests one after another, each starting when the previous one ends.

The aggregated endpoint (a "backend for frontend") moves the dependent calls to where round trips are cheap. The cost is an endpoint per screen that the frontend and backend teams must keep in sync; GraphQL is another way to get the same effect.
