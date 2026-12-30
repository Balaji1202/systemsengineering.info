```java
import com.sun.net.httpserver.HttpServer;

import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.Set;

public class RedirectBypass {
    // the only destination this feature may fetch from (a partner's image host in real life)
    static final Set<String> ALLOWED = Set.of("localhost:8978");

    static boolean allowed(URI u) {
        return "http".equals(u.getScheme()) && ALLOWED.contains(u.getHost() + ":" + u.getPort());
    }

    // checks the first URL, then lets the client follow redirects anywhere
    static String fetchFirstHopOnly(String url) throws Exception {
        URI u = URI.create(url);
        if (!allowed(u)) return "BLOCKED";
        var http = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NORMAL).build();
        return http.send(HttpRequest.newBuilder(u).build(), HttpResponse.BodyHandlers.ofString()).body();
    }

    // follows redirects itself, checking every hop
    static String fetchEveryHop(String url) throws Exception {
        var http = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER).build();
        for (int hop = 0; hop < 3; hop++) {
            URI u = URI.create(url);
            if (!allowed(u)) return "BLOCKED at hop " + hop + ": " + u;
            var r = http.send(HttpRequest.newBuilder(u).build(), HttpResponse.BodyHandlers.ofString());
            if (r.statusCode() / 100 != 3) return r.body();
            url = u.resolve(r.headers().firstValue("Location").orElseThrow()).toString();
        }
        return "BLOCKED: too many redirects";
    }

    public static void main(String[] args) throws Exception {
        var loopback = InetAddress.getLoopbackAddress();
        HttpServer internal = HttpServer.create(new InetSocketAddress(loopback, 8977), 0);
        internal.createContext("/", ex -> {
            byte[] b = "{\"secret_key\":\"FAKE-SECRET-123\"}".getBytes();
            ex.sendResponseHeaders(200, b.length);
            ex.getResponseBody().write(b);
            ex.close();
        });
        HttpServer partner = HttpServer.create(new InetSocketAddress(loopback, 8978), 0);
        partner.createContext("/", ex -> {                      // a partner host that turned hostile
            ex.getResponseHeaders().add("Location", "http://127.0.0.1:8977/latest/meta-data");
            ex.sendResponseHeaders(302, -1);
            ex.close();
        });
        internal.start();
        partner.start();

        String url = "http://localhost:8978/avatar.png";
        System.out.println("first hop only: " + fetchFirstHopOnly(url));
        System.out.println("every hop:      " + fetchEveryHop(url));
        internal.stop(0);
        partner.stop(0);
    }
}
```

```
first hop only: {"secret_key":"FAKE-SECRET-123"}
every hop:      BLOCKED at hop 1: http://127.0.0.1:8977/latest/meta-data
```

The first fetcher checked `http://localhost:8978/avatar.png`, which is allowed, and then `HttpClient` followed the `302` on its own, to an address the check never saw. A partner host doesn't need to be malicious for this to happen; it only needs an open redirect somewhere, or to be compromised.

The fix turns automatic redirects off and runs the same check on every `Location`, with a cap on the number of hops. In a real fetcher, combine it with the address checks from the article, since an allow-listed *name* can also resolve to an internal address.
