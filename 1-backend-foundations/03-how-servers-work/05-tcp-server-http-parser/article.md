# A TCP server and an HTTP parser

A client sends `POST /api/orders` with some headers and a JSON body, and a Spring controller receives it as a method call. In between sits a program that takes raw bytes off a TCP connection and turns them into a request. Here you write that program, about 120 lines of plain Java. Afterwards, headers and status codes stop being abstract: they're lines of text your code reads and writes.

We build on the system calls from [Processes, file descriptors and system calls](info:processes-syscalls): `accept` gives us a connection, `read` and `write` move bytes. Java's `ServerSocket` and `Socket` wrap exactly those calls.

## What an HTTP/1.1 request is

Plain text over a TCP connection:

```
POST /orders HTTP/1.1\r\n
Host: localhost:9000\r\n
Content-Type: application/json\r\n
Content-Length: 25\r\n
\r\n
{"sku":"A-10234","qty":2}
```

The rules, in order:

1. **Request line**: method, path and version, separated by single spaces, ending with `\r\n` (carriage return, line feed).
2. **Headers**: one `Name: value` per line, each ending with `\r\n`. Header names are case-insensitive.
3. **A blank line**, `\r\n` on its own, ends the headers.
4. **Body**: exactly `Content-Length` bytes, if that header is present.

A response has the same shape: a status line (`HTTP/1.1 200 OK`), headers, a blank line, then the body.

## TCP is a stream, not messages

This is the idea that trips everyone. When a client sends a request, your server does **not** receive one tidy message. TCP delivers a stream of bytes. One `read` may return half a request, or one and a half, or two whole requests sent back to back on a kept-alive connection.

Code that assumes "one read is one request" works in testing, where requests are small and the network is fast, and fails in production. A parser must keep reading until it has a complete line, then complete headers, then exactly `Content-Length` bytes of body, and never assume where the boundaries fall.

## Step 1: an echo server

The smallest possible network server sends back whatever bytes arrive. Save `Echo.java`:

```java
import java.io.IOException;
import java.net.ServerSocket;
import java.net.Socket;

public class Echo {
    public static void main(String[] args) throws Exception {
        try (var server = new ServerSocket(9000)) {
            System.out.println("echo server on 9000");
            while (true) {
                Socket client = server.accept();                 // blocks until someone connects
                Thread.startVirtualThread(() -> {
                    try (client) {
                        client.getInputStream().transferTo(client.getOutputStream());
                    } catch (IOException e) {
                        // the client went away; nothing to do
                    }
                });
            }
        }
    }
}
```

`new ServerSocket(9000)` creates the listening socket. `accept()` waits for a client and returns a new `Socket` for it, the new file descriptor from `strace`'s `accept` line. Each client gets its own virtual thread, as in [Threads and event loops](info:threads-event-loops), so the loop can go straight back to `accept`. `transferTo` copies input to output until the client closes, and `try (client)` closes the socket however the block ends.

Run it and connect with `nc` (netcat) from two or three terminals at once; each echoes independently:

```bash
java Echo.java &
nc localhost 9000
```

## Step 2: parse HTTP

Now the real thing. Save `Http.java`:

```java
import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

public class Http {
    record Request(String method, String path, String version, Map<String, String> headers, byte[] body) {}

    static final int MAX_LINE = 8 * 1024;          // longest request line or header line
    static final int MAX_HEADERS = 100;            // most header lines
    static final int MAX_BODY = 1024 * 1024;       // largest body: 1 MB

    public static void main(String[] args) throws Exception {
        try (var server = new ServerSocket(9000, 1024)) {
            System.out.println("http server on 9000");
            while (true) {
                Socket client = server.accept();
                Thread.startVirtualThread(() -> handle(client));
            }
        }
    }

    static void handle(Socket client) {
        try (client) {
            client.setSoTimeout(10_000);           // 10 s of silence ends the connection
            var in = new BufferedInputStream(client.getInputStream());
            var out = new BufferedOutputStream(client.getOutputStream());
            while (true) {                         // keep-alive: many requests on one connection
                Request request;
                try {
                    request = readRequest(in);
                } catch (EOFException | SocketTimeoutException e) {
                    return;                        // client left or went quiet: close
                } catch (IOException e) {
                    write(out, 400, "Bad Request", "", true);
                    return;
                }
                String text = "you sent " + request.method() + " " + request.path()
                        + " (" + request.body().length + " body bytes)\n";
                boolean close = "close".equalsIgnoreCase(request.headers().get("connection"));
                write(out, 200, "OK", text, close);
                if (close) return;
            }
        } catch (IOException e) {
            // the connection broke while writing; nothing to do
        }
    }

    static Request readRequest(InputStream in) throws IOException {
        String requestLine = readLine(in);
        String[] parts = requestLine.split(" ");
        if (parts.length != 3 || !parts[2].startsWith("HTTP/")) {
            throw new IOException("bad request line");
        }

        var headers = new HashMap<String, String>();
        for (int count = 0; ; count++) {
            String line = readLine(in);
            if (line.isEmpty()) break;             // blank line: end of headers
            if (count == MAX_HEADERS) throw new IOException("too many headers");
            int colon = line.indexOf(':');
            if (colon <= 0) throw new IOException("bad header");
            headers.put(line.substring(0, colon).trim().toLowerCase(), line.substring(colon + 1).trim());
        }

        byte[] body = new byte[0];
        String length = headers.get("content-length");
        if (length != null) {
            int n;
            try {
                n = Integer.parseInt(length);
            } catch (NumberFormatException e) {
                throw new IOException("bad content-length");
            }
            if (n < 0 || n > MAX_BODY) throw new IOException("bad content-length");
            body = in.readNBytes(n);                // reads until it has n bytes or the stream ends
            if (body.length < n) throw new EOFException();
        }
        return new Request(parts[0], parts[1], parts[2], headers, body);
    }

    // Reads one line ending in \n (with an optional \r before it), refusing lines longer than MAX_LINE.
    static String readLine(InputStream in) throws IOException {
        var line = new StringBuilder();
        while (true) {
            int b = in.read();
            if (b < 0) {
                if (line.isEmpty()) throw new EOFException();
                throw new IOException("connection ended mid-line");
            }
            if (b == '\n') break;
            if (line.length() == MAX_LINE) throw new IOException("line too long");   // check BEFORE growing
            line.append((char) b);
        }
        int last = line.length() - 1;
        if (last >= 0 && line.charAt(last) == '\r') line.setLength(last);
        return line.toString();
    }

    static void write(OutputStream out, int status, String reason, String text, boolean close) throws IOException {
        byte[] body = text.getBytes(StandardCharsets.UTF_8);
        String head = "HTTP/1.1 " + status + " " + reason + "\r\n"
                + "Content-Type: text/plain; charset=utf-8\r\n"
                + "Content-Length: " + body.length + "\r\n"
                + (close ? "Connection: close\r\n" : "")
                + "\r\n";
        out.write(head.getBytes(StandardCharsets.ISO_8859_1));
        out.write(body);
        out.flush();
    }
}
```

Read it slowly. Each piece answers one rule or one way things go wrong.

**Buffering.** `BufferedInputStream` reads from the socket in chunks of 8 KB and hands out bytes one at a time from memory. Without it, every `in.read()` would be a system call. `readLine` loops until it sees `\n`, however many network reads that takes: this is how the parser copes with TCP being a stream.

**One reader for everything.** The body is read from the same `in` as the headers. The buffer may already hold body bytes it pulled from the socket while we read the headers. Reading the body from `client.getInputStream()` directly would skip those bytes.

**Bytes, not text.** HTTP headers are bytes. `readLine` turns each byte into one `char`, which is exactly the ISO-8859-1 charset, and the response head is written back with ISO-8859-1. The body stays as `byte[]`: decoding a binary body (an image upload) as UTF-8 would corrupt it.

**Limits everywhere.** `MAX_LINE`, `MAX_HEADERS` and `MAX_BODY` bound how much memory one client can make us use. Never trust `Content-Length` without a cap, or a client can ask you to allocate 2 GB.

**A read timeout.** `setSoTimeout(10_000)` makes any `read` that waits more than 10 seconds throw `SocketTimeoutException`. Without it, a client that connects and sends nothing holds a thread and a file descriptor forever. Sending a request very slowly, to tie up servers this way, is an attack called **slowloris**.

**Keep-alive.** After a response, the loop reads the next request from the same connection, as HTTP/1.1 expects ([HTTP versions, keep-alive and connection pools](info:http-versions)). It stops when the client closes, goes quiet, or asks for `Connection: close`.

## See it work

Start the server in the Linux lab from [Processes, file descriptors and system calls](info:processes-syscalls) (stop the echo server first with `kill %1`: both use port 9000; and macOS's `nc` lacks the `-q` option used below). Try it with `curl`:

```bash
java Http.java &
curl -s localhost:9000/hello
curl -s -X POST -d "sku=A-10234&qty=2" localhost:9000/orders
```

```
you sent GET /hello (0 body bytes)
you sent POST /orders (17 body bytes)
```

Keep-alive: ask for two URLs in one `curl` and look at its verbose log:

```bash
curl -sv localhost:9000/a localhost:9000/b 2>&1 | grep -i -E "reusing|you sent"
```

```
you sent GET /a (0 body bytes)
* Reusing existing http: connection with host localhost
you sent GET /b (0 body bytes)
```

Bad input gets a `400` and a closed connection. Send raw bytes with `printf` and `nc`:

```bash
printf 'garbage\r\n\r\n' | nc -q 2 localhost 9000
printf 'POST / HTTP/1.1\r\nContent-Length: -5\r\n\r\n' | nc -q 2 localhost 9000
```

Both print:

```
HTTP/1.1 400 Bad Request
Content-Type: text/plain; charset=utf-8
Content-Length: 0
Connection: close
```

The idle timeout: connect and send nothing (`-d` tells `nc` not to read your keyboard, so it exits as soon as the server hangs up):

```bash
time nc -d localhost 9000
```

```
real	0m10.005s
```

### Prove that TCP is a stream

This client sends one request in four pieces, flushing each and pausing 300 ms in between, so they arrive as separate network reads. Save `SplitClient.java`:

```java
import java.io.OutputStream;
import java.net.Socket;
import java.nio.charset.StandardCharsets;

public class SplitClient {
    public static void main(String[] args) throws Exception {
        String[] pieces = {"GET /sp", "lit HTTP/1.1\r\nHo", "st: x\r\n", "\r\n"};
        try (var socket = new Socket("localhost", 9000)) {
            OutputStream out = socket.getOutputStream();
            for (String piece : pieces) {
                out.write(piece.getBytes(StandardCharsets.US_ASCII));
                out.flush();                       // send this piece on its own
                Thread.sleep(300);
            }
            byte[] reply = new byte[500];
            int n = socket.getInputStream().read(reply);
            String text = new String(reply, 0, n, StandardCharsets.UTF_8);
            System.out.print(text.substring(text.indexOf("\r\n\r\n") + 4));
        }
    }
}
```

```
you sent GET /split (0 body bytes)
```

The pieces split the request line, and even a header name, in the middle. The server didn't notice, because `readLine` keeps reading until `\n`.

```warn header="BufferedReader.readLine() has no limit"
It's tempting to read headers with `BufferedReader.readLine()` and check the length afterwards. But `readLine()` keeps growing its buffer until it sees a newline, so a client that sends bytes forever without one never reaches your check. We measured it: a server using `readLine()`, started with a small heap (`java -Xmx64m`), got a client that sent 200 MB with no newline. The handler died with `java.lang.OutOfMemoryError: Java heap space`. The server survived to serve the next request only because the error hit one virtual thread; with many such clients at once, an attacker can pressure the whole JVM. That's why our `readLine` checks the length **before** it appends each byte.
```

## What a real server adds

Our parser is honest but small. Production servers (Tomcat, Jetty, Netty, the JDK's `HttpServer`) also handle:

- `Transfer-Encoding: chunked` bodies, whose length isn't known in advance,
- `Expect: 100-continue`, pipelining, HTTP/2 and TLS,
- careful validation of every character, because two servers that parse the same bytes differently can be tricked into disagreeing about where one request ends. That attack is **request smuggling**, and the second task below shows the simplest defense.

Writing one yourself, once, makes all of that easier to reason about. You'd use a real one in production.

## Summary

- An HTTP/1.1 request is text: a request line, headers, a blank line, and a `Content-Length` body.
- TCP is a byte stream. Read until you have a full line, full headers and exactly the body's length; never assume one read is one request.
- Buffer reads, and read the body through the same buffer as the headers.
- Treat headers as ISO-8859-1 bytes and bodies as `byte[]`.
- Bound everything: line length (checked before growing), header count, body size, and idle time with `setSoTimeout`.
- `BufferedReader.readLine()` is unbounded; don't use it on untrusted input.
