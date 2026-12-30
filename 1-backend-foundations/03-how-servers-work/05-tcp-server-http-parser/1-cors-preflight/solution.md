CORS is nothing more than response headers. Let `write` take extra headers, and leave out the body headers for `204`:

```java
static void write(OutputStream out, int status, String reason, String text, boolean close,
                  Map<String, String> extra) throws IOException {
    byte[] body = text.getBytes(StandardCharsets.UTF_8);
    var head = new StringBuilder("HTTP/1.1 " + status + " " + reason + "\r\n");
    if (status != 204) {
        head.append("Content-Type: text/plain; charset=utf-8\r\n");
        head.append("Content-Length: ").append(body.length).append("\r\n");
    }
    extra.forEach((name, value) -> head.append(name).append(": ").append(value).append("\r\n"));
    if (close) head.append("Connection: close\r\n");
    head.append("\r\n");
    out.write(head.toString().getBytes(StandardCharsets.ISO_8859_1));
    out.write(body);
    out.flush();
}
```

(The two `400` calls pass `Map.of()`.) Then add `import java.util.LinkedHashMap;` and, in `handle`, after reading the request:

```java
static final String ALLOWED_ORIGIN = "http://localhost:8000";

// ...
boolean close = "close".equalsIgnoreCase(request.headers().get("connection"));
String origin = request.headers().get("origin");
Map<String, String> cors = ALLOWED_ORIGIN.equals(origin)
        ? Map.of("Access-Control-Allow-Origin", origin, "Vary", "Origin")
        : Map.of();
if (request.method().equals("OPTIONS")) {           // a CORS preflight
    var preflight = new LinkedHashMap<>(cors);
    if (!cors.isEmpty()) {
        preflight.put("Access-Control-Allow-Methods", "GET, POST");
        preflight.put("Access-Control-Allow-Headers", "Content-Type, X-Request-Id");
        preflight.put("Access-Control-Max-Age", "600");
    }
    write(out, 204, "No Content", "", close, preflight);
    if (close) return;
    continue;
}
String text = "you sent " + request.method() + " " + request.path()
        + " (" + request.body().length + " body bytes)\n";
write(out, 200, "OK", text, close, cors);
if (close) return;
```

Testing the preflight:

```bash
curl -si -X OPTIONS localhost:9000/orders -H "Origin: http://localhost:8000" \
  -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: content-type"
```

```
HTTP/1.1 204 No Content
Vary: Origin
Access-Control-Allow-Origin: http://localhost:8000
Access-Control-Allow-Methods: GET, POST
Access-Control-Allow-Headers: Content-Type, X-Request-Id
Access-Control-Max-Age: 600
```

With `-H "Origin: http://evil.example"` the response has no `Access-Control-*` headers, so the browser refuses to hand the response to that page's JavaScript.

`Vary: Origin` tells caches that the response depends on the `Origin` header, so a cached answer for one origin isn't served to another. And note what CORS is not: it's the browser protecting its user. The server still received and answered the request from `evil.example`; `curl` doesn't care about CORS at all. Authorization is still your server's job. [CORS](https://balaji1202.github.io/java.info/cors.html) shows the Spring way.
