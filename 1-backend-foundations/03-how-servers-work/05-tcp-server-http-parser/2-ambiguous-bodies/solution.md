Today, `headers.put` keeps the **last** `Content-Length`, so the first request waits for 30 bytes of body (and times out). The second request's `Transfer-Encoding` is ignored and 3 bytes are read as the body.

That's dangerous behind a proxy. If the proxy believes the first `Content-Length` (or honors `chunked`) while your server believes something else, the two disagree about where the request ends. Bytes the proxy considered part of one request's body, your server reads as the start of the **next** request on the same connection, possibly another user's. This is **request smuggling**. The standard says a message with both headers, or with conflicting lengths, must be rejected or handled very carefully; refusing is the simple, safe choice.

In `readRequest`, detect the duplicate as headers are stored:

```java
String name = line.substring(0, colon).trim().toLowerCase();
if (headers.put(name, line.substring(colon + 1).trim()) != null && name.equals("content-length")) {
    throw new IOException("duplicate content-length");
}
```

and before reading the body:

```java
if (headers.containsKey("transfer-encoding")) {
    throw new UnsupportedOperationException("transfer-encoding not supported");
}
```

In `handle`, answer it before the general `IOException` case:

```java
} catch (UnsupportedOperationException e) {
    write(out, 501, "Not Implemented", "", true);
    return;
} catch (IOException e) {
    write(out, 400, "Bad Request", "", true);
    return;
}
```

```bash
printf 'POST / HTTP/1.1\r\nContent-Length: 3\r\nContent-Length: 30\r\n\r\nabc' | nc -q 2 localhost 9000
printf 'POST / HTTP/1.1\r\nTransfer-Encoding: chunked\r\nContent-Length: 3\r\n\r\nabc' | nc -q 2 localhost 9000
```

```
HTTP/1.1 400 Bad Request
...
HTTP/1.1 501 Not Implemented
...
```

Both responses close the connection: after a request you couldn't frame, you can't know where the next one starts.
