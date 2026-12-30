Compute the `ETag` once from a hash of the body. Check `If-None-Match` before doing any other work, and compress only if the client accepts it:

```java
import com.sun.net.httpserver.*;
import java.io.ByteArrayOutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.zip.GZIPOutputStream;

// Serves the product list with an ETag, and gzip when the client accepts it.
public class CatalogServer {
    public static void main(String[] args) throws Exception {
        byte[] json = Compress.products(3_000).getBytes(StandardCharsets.UTF_8);
        String etag = "\"" + HexFormat.of().formatHex(
            MessageDigest.getInstance("SHA-256").digest(json), 0, 8) + "\"";

        var server = HttpServer.create(new InetSocketAddress(8085), 128);
        server.createContext("/products", ex -> {
            var headers = ex.getResponseHeaders();
            headers.set("ETag", etag);
            headers.set("Cache-Control", "no-cache");             // may store, must revalidate
            headers.set("Vary", "Accept-Encoding");               // gzip and plain are different variants
            if (etag.equals(ex.getRequestHeaders().getFirst("If-None-Match"))) {
                ex.sendResponseHeaders(304, -1);                  // "you already have it"
                ex.close();
                return;
            }
            byte[] body = json;
            String accept = ex.getRequestHeaders().getFirst("Accept-Encoding");
            if (accept != null && accept.contains("gzip")) {
                var bytes = new ByteArrayOutputStream();
                try (var gz = new GZIPOutputStream(bytes) {{ def.setLevel(1); }}) { gz.write(json); }
                body = bytes.toByteArray();
                headers.set("Content-Encoding", "gzip");
            }
            headers.set("Content-Type", "application/json");
            ex.sendResponseHeaders(200, body.length);
            try (var out = ex.getResponseBody()) { out.write(body); }
        });
        server.start();
    }
}
```

It reuses `Compress.products` from the article. Compile both and run it, then:

```bash
curl -s -o /dev/null -w "plain   %{http_code} %{size_download} bytes\n" localhost:8085/products
curl -s -o /dev/null -H 'Accept-Encoding: gzip' -w "gzip    %{http_code} %{size_download} bytes\n" localhost:8085/products
curl -s -o /dev/null -H 'If-None-Match: "7c5e031a148497a2"' -w "304     %{http_code} %{size_download} bytes\n" localhost:8085/products
```

```
plain   200 715775 bytes
gzip    200 193783 bytes
304     304 0 bytes
```

(Use the `ETag` your server prints in its response headers, `curl -sI localhost:8085/products`; it's the same as here only if your data is identical.)

`Cache-Control: no-cache` doesn't mean "don't cache". It means a cache may store the response but must check with the server before using it, which is exactly the `ETag` round trip. `Vary: Accept-Encoding` tells shared caches that the gzipped and plain bodies are different variants, so a cache never serves the gzipped body to a client that didn't ask for it.
