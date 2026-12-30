# Payload costs: bytes, compression, and serialization

An endpoint returns 2 MB of JSON so a screen can show 20 rows. Every one of those bytes is paid for: in bandwidth, in time on slow networks, and in money for egress. Compressing, sending less, and caching what doesn't change apply to public APIs and to service-to-service traffic alike. The server side adds one more cost to count: the **CPU time** to serialize, compress, and parse bytes at both ends, multiplied by your request rate.

## What a response costs

For a response of `S` bytes sent at `R` requests per second:

- **Serialization CPU** on the server: turning objects into JSON.
- **Compression CPU** on the server, if you compress, and decompression on the client.
- **Transfer time**: `S / bandwidth`, plus round trips. TCP starts each new connection slowly (**slow start**): the first round trip can carry only about 10 packets, roughly 14 KB, and the window doubles each round trip after that. A 10 KB response needs one round trip; a 700 KB one needs several, however fast the link. [DNS, TCP and TLS](info:dns-tcp-tls) covers the handshake side.
- **Memory**: a response built fully in memory before it's sent costs `S` per in-flight request.
- **Egress fees**: cloud providers charge for bytes leaving a zone or region ([Managed services and cost](info:managed-services-cost)).
- **Parse time on the client**: parsing megabytes of JSON on a mid-range phone blocks the main thread and freezes the screen.

The cheapest byte is the one you don't send. Then comes the byte you compress cheaply.

## Measured: compression levels

Here's a realistic product list: 3,000 products with ids, SKUs, names, prices, ratings, short descriptions, and timestamps. The program builds it as JSON and gzips it at four levels with the JDK's `GZIPOutputStream`, keeping the fastest of 50 runs per level:

```java
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.zip.*;

public class Compress {
    public static void main(String[] args) throws Exception {
        byte[] json = products(3_000).getBytes(StandardCharsets.UTF_8);
        System.out.printf("uncompressed  %,9d bytes%n", json.length);
        for (int level : new int[] {1, 4, 6, 9}) {
            byte[] out = null;
            long best = Long.MAX_VALUE;
            for (int run = 0; run < 50; run++) {            // repeat, keep the fastest run
                long t0 = System.nanoTime();
                out = gzip(json, level);
                best = Math.min(best, System.nanoTime() - t0);
            }
            System.out.printf("gzip level %d  %,9d bytes (%4.1f%%)  %5.2f ms%n",
                level, out.length, 100.0 * out.length / json.length, best / 1e6);
        }
    }

    static byte[] gzip(byte[] data, int level) throws Exception {
        var bytes = new ByteArrayOutputStream();
        try (var gz = new GZIPOutputStream(bytes) {{ def.setLevel(level); }}) {
            gz.write(data);
        }
        return bytes.toByteArray();
    }

    static String products(int n) {
        var rnd = new Random(1);
        String[] adjectives = {"oak", "walnut", "steel", "linen", "velvet", "rattan", "marble", "glass"};
        String[] items = {"side table", "armchair", "floor lamp", "bookshelf", "rug", "bed frame", "desk"};
        String[] phrases = {"hand finished", "ships in 3 days", "assembly required", "easy to clean",
                            "fits small spaces", "made in Portugal", "sustainably sourced", "two year warranty"};
        var sb = new StringBuilder("[");
        for (int i = 0; i < n; i++) {
            if (i > 0) sb.append(',');
            sb.append("{\"id\":\"").append(new UUID(rnd.nextLong(), rnd.nextLong()))
              .append("\",\"sku\":\"SKU-").append(100_000 + rnd.nextInt(900_000))
              .append("\",\"name\":\"").append(adjectives[rnd.nextInt(adjectives.length)]).append(' ')
              .append(items[rnd.nextInt(items.length)])
              .append("\",\"priceCents\":").append(1_000 + rnd.nextInt(200_000))
              .append(",\"stock\":").append(rnd.nextInt(500))
              .append(",\"rating\":").append(String.format("%.1f", 1 + rnd.nextDouble() * 4))
              .append(",\"description\":\"");
            for (int w = 0; w < 3; w++) sb.append(phrases[rnd.nextInt(phrases.length)]).append(". ");
            sb.append("\",\"updatedAt\":\"2026-").append(String.format("%02d-%02dT%02d:%02d:00Z",
                1 + rnd.nextInt(12), 1 + rnd.nextInt(28), rnd.nextInt(24), rnd.nextInt(60)))
              .append("\"}");
        }
        return sb.append(']').toString();
    }
}
```

The sizes are exact; the times are a typical run on a laptop:

```
uncompressed    715,775 bytes
gzip level 1    193,783 bytes (27.1%)   2.31 ms
gzip level 4    172,532 bytes (24.1%)   4.69 ms
gzip level 6    155,531 bytes (21.7%)   6.96 ms
gzip level 9    150,584 bytes (21.0%)  14.02 ms
```

What to read from it:

- **Level 1 already does most of the work.** 716 KB became 194 KB, 3.7 times smaller, for about 2 ms of CPU.
- **Higher levels cost far more CPU for a little more.** Level 9 takes six times the CPU of level 1 to save another 22% of bytes. For responses generated per request, a low level (1 to 4) is usually the sweet spot. High levels, and Brotli at high settings, belong to **static** files that you compress once at build time.
- **Your data decides the ratio.** Random ids and numbers don't compress; repeated field names and phrases do. This list compressed about 4×. Very repetitive JSON can compress 20× and more. Measure your own responses.

At 500 requests per second, 7 ms per response at level 6 is 3.5 CPU-seconds every second: three and a half cores just for compression. At level 1 it's about one core. That's why the level is a decision, not a default, and why many teams compress at a proxy or CDN built for it.

## Is it worth it? Do the transfer math

Compression trades server CPU for transfer time. On a fast link, the bytes are almost free; on a slow one, they dominate. Serving the product list from a local server (`CatalogServer.java` in task 1's solution) and fetching it with `curl` on the same laptop:

```
plain   200 715775 bytes 0.001398s
gzip    200 193783 bytes 0.003568s
```

Locally, gzip made it **slower**: the network is free, so you only pay the CPU. Now put a phone on a 10 Mbit/s mobile connection in front of it:

```text
uncompressed: 715,775 bytes × 8 / 10,000,000 bit/s ≈ 573 ms
gzip level 1: 193,783 bytes × 8 / 10,000,000 bit/s ≈ 155 ms   (+2 ms to compress)
```

Over a real network, the 2 ms of CPU buys back more than 400 ms of transfer. Compress responses that go over real networks to real clients; skip tiny responses (under about 1 KB, where the headers dominate) and content that's already compressed (images, video, archives).

```warn header="Don't benchmark payloads on localhost alone"
A local benchmark has infinite bandwidth and zero latency, so it makes compression look like pure cost and large payloads look free. Add the transfer time for your users' real connections to the numbers, or test through a throttled network.
```

## Send fewer bytes

Before you compress, ask whether the bytes need to exist:

- **Return only the fields the screen uses.** A list endpoint returning 15 fields per product when the list shows 3 wastes serialization, bytes, and client parsing. Sparse fieldsets (`?fields=id,name,priceCents`), GraphQL selections, or a dedicated endpoint for the screen fix it. Task 2 measures it.
- **Paginate** with sensible default limits. [Pagination](https://balaji1202.github.io/java.info/pagination.html) on java.info covers keyset pagination.
- **Don't resend what the client has.** An `ETag` header identifies a version of the response. The client sends it back in `If-None-Match`, and if nothing changed the server answers `304 Not Modified` with no body:

  ```
  $ curl -s -D - -o /dev/null -H 'If-None-Match: "7c5e031a148497a2"' localhost:8085/products
  HTTP/1.1 304 Not Modified
  Etag: "7c5e031a148497a2"
  Cache-control: no-cache
  ```

  Zero body bytes instead of 194 KB. The server still runs the request, so this saves transfer and client parsing, not necessarily server work. [Caching for performance](info:caching-performance) covers the server side.
- **Send changes, not state.** For live data, stream the events that changed ([Server-sent events](info:server-sent-events)) instead of re-fetching the whole list.
- **Leave out server-only data**: internal ids, audit fields, and anything the client shouldn't see anyway.

## Serialization formats

JSON is verbose and parsing it creates many objects, but it's readable, debuggable, and every browser speaks it. [Encoding](info:encoding) compared JSON with binary formats such as Protocol Buffers, which are smaller and faster to parse. A rough guide:

| Situation | Usual choice |
|---|---|
| Public API consumed by browsers | JSON, compressed, with field selection |
| High-volume internal service-to-service calls | Protocol Buffers over gRPC |
| Events in a log or stream | Avro or Protocol Buffers with a schema registry |
| Large analytical exports | Columnar formats (Parquet, Arrow) |

Before switching formats for speed, **profile**. Serialization is often a small share next to the database and the network, and cutting fields usually saves more than changing format. [Reading profiles](info:reading-profiles) shows how to check.

## Connections and distance

Bytes travel over connections, and connections have their own costs:

- **Reuse connections.** A new HTTPS connection costs a TCP handshake and a TLS handshake before the first byte. Keep-alive and HTTP/2's multiplexing ([HTTP versions](info:http-versions)) pay that once for thousands of requests. A service that creates a new `HttpClient` per call pays it every time.
- **Distance is a floor.** Light in optical fiber covers about 200 km per millisecond, so a round trip across the Atlantic costs 70 to 90 ms whatever your code does. Keep chatty calls inside a region, put static content on a CDN near users, and count round trips on cross-region paths: each one costs the full distance ([N+1 queries](info:n-plus-one) showed how they multiply).
- **Stream large responses.** Writing the response as it's produced lets the first bytes arrive early and avoids holding the whole body in memory.

## Summary

- A response costs serialization and compression CPU, transfer time (bandwidth plus TCP slow start), server memory, egress fees, and client parse time.
- gzip level 1 shrank a 716 KB product list to 194 KB for about 2 ms of CPU; level 9 cost six times the CPU for 22% fewer bytes. Use low levels for dynamic responses, high levels for static files.
- Compression loses on localhost and wins on real networks: do the transfer math for your users' connections.
- Send fewer bytes first: field selection, pagination, `ETag` and `304`, and deltas instead of full state.
- Profile before switching serialization formats. Reuse connections, and respect the speed of light on cross-region paths.
