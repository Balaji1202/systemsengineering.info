In `handshake`, after reading the headers and before computing the accept key:

```java
static final Set<String> ALLOWED_ORIGINS = Set.of("http://localhost:8000");

// ...
String origin = headers.get("origin");
if (origin != null && !ALLOWED_ORIGINS.contains(origin)) {
    out.write("HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
    out.flush();
    return false;
}
```

(with `import java.util.Set;`). Test it:

```bash
curl -si --max-time 2 -H "Connection: Upgrade" -H "Upgrade: websocket" -H "Sec-WebSocket-Version: 13" \
  -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" -H "Origin: http://evil.example" localhost:9100/stream | head -1
curl -si --max-time 2 -H "Connection: Upgrade" -H "Upgrade: websocket" -H "Sec-WebSocket-Version: 13" \
  -H "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==" -H "Origin: http://localhost:8000" localhost:9100/stream | head -4
```

```
HTTP/1.1 403 Forbidden
HTTP/1.1 101 Switching Protocols
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=
```

`SlowClient` still connects because it sends no `Origin` header at all, and our check lets that through. Programs other than browsers don't send one, and any program can send whatever `Origin` it likes.

That doesn't make the check useless, because it defends against a specific attack: a page on another site, running in your user's **browser**, opening a WebSocket that the browser sends your session cookie with. Browsers always set `Origin` truthfully and scripts can't change it, so the check stops exactly that. It isn't authentication. Non-browser clients must still prove who they are, for example with a token checked during the handshake. If your server only serves browsers, you can also refuse handshakes with no `Origin`.
