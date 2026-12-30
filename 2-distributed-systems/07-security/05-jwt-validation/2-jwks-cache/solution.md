```java
import com.nimbusds.jose.jwk.JWK;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.sun.net.httpserver.HttpServer;

import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.security.PublicKey;
import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;

public class JwksCache {
    private final URI uri;
    private final long ttlMs, minRefreshMs, maxStaleMs;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
    private volatile Map<String, PublicKey> keys = Map.of();
    private volatile long fetchedAt = 0, lastAttempt = 0;

    JwksCache(URI uri, long ttlMs, long minRefreshMs, long maxStaleMs) {
        this.uri = uri; this.ttlMs = ttlMs; this.minRefreshMs = minRefreshMs; this.maxStaleMs = maxStaleMs;
    }

    PublicKey byKid(String kid) {
        long now = System.currentTimeMillis();
        if (now - fetchedAt > ttlMs) refresh();                          // expired (or never fetched)
        if (System.currentTimeMillis() - fetchedAt > maxStaleMs) return null;   // FAIL CLOSED
        PublicKey k = keys.get(kid);
        if (k == null && refresh()) k = keys.get(kid);                   // unknown kid: maybe a rotation
        return k;
    }

    private synchronized boolean refresh() {
        long now = System.currentTimeMillis();
        if (now - lastAttempt < minRefreshMs) return false;              // rate limit: no fetch storms
        lastAttempt = now;
        try {
            var rsp = http.send(HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(2)).build(),
                    HttpResponse.BodyHandlers.ofString());
            if (rsp.statusCode() != 200) return false;
            var fresh = new HashMap<String, PublicKey>();
            for (JWK jwk : JWKSet.parse(rsp.body()).getKeys()) {
                fresh.put(jwk.getKeyID(), jwk.toRSAKey().toPublicKey());
            }
            keys = Map.copyOf(fresh);
            fetchedAt = now;
            return true;
        } catch (Exception e) {
            return false;                                               // keep the old keys until maxStale
        }
    }

    public static void main(String[] args) throws Exception {
        var k1 = new RSAKeyGenerator(2048).keyID("k1").generate();
        var k2 = new RSAKeyGenerator(2048).keyID("k2").generate();
        List<JWK> published = new CopyOnWriteArrayList<>(List.of(k1.toPublicJWK()));
        AtomicInteger fetches = new AtomicInteger();
        HttpServer idp = HttpServer.create(new InetSocketAddress("127.0.0.1", 8091), 0);
        idp.createContext("/jwks.json", ex -> {
            fetches.incrementAndGet();
            byte[] b = new JWKSet(published).toString().getBytes();
            ex.sendResponseHeaders(200, b.length);
            ex.getResponseBody().write(b);
            ex.close();
        });
        idp.start();

        var cache = new JwksCache(URI.create("http://127.0.0.1:8091/jwks.json"), 3_000, 1_000, 6_000);
        for (int i = 0; i < 1000; i++) cache.byKid("k1");
        System.out.println("1000 lookups of k1: fetches = " + fetches.get());

        published.add(k2.toPublicJWK());                                  // the IdP rotates
        Thread.sleep(1_100);
        System.out.println("k2 after rotation: " + (cache.byKid("k2") != null) + ", fetches = " + fetches.get());

        int found = 0;
        long t0 = System.currentTimeMillis();
        for (int i = 0; i < 5000; i++) {
            if (cache.byKid(UUID.randomUUID().toString()) != null) found++;
            if (i % 1000 == 999) Thread.sleep(500);                      // an attack spread over a few seconds
        }
        System.out.println("5000 random kids in " + (System.currentTimeMillis() - t0) + " ms: found " + found
                + ", fetches = " + fetches.get());

        idp.stop(0);                                                      // the key server dies
        Thread.sleep(3_500);
        System.out.println("server down 3.5 s, k1 still known: " + (cache.byKid("k1") != null));
        Thread.sleep(3_000);
        System.out.println("server down 6.5 s, k1 still known: " + (cache.byKid("k1") != null));
    }
}
```

With a 3 s TTL, a 1 s minimum refresh interval and 6 s maximum staleness (short so the test runs quickly), a typical run:

```
1000 lookups of k1: fetches = 1
k2 after rotation: true, fetches = 2
5000 random kids in 2560 ms: found 0, fetches = 4
server down 3.5 s, k1 still known: true
server down 6.5 s, k1 still known: false
```

The rotated key is found with exactly one extra fetch. Five thousand bogus `kid`s over two and a half seconds caused two fetches, because refreshes are rate-limited. With the server down, the cached key keeps working until the set is six seconds old, and then the cache **fails closed**: better to reject every token than to accept unverified ones.

Two things to add in production: log *why* a lookup failed ("key server unreachable for 6 s" should page someone; "unknown kid" usually shouldn't), and use real intervals (minutes for the TTL, tens of seconds for the refresh limit).
