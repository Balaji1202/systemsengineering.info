# HTTP versions, keep-alive and connection pools

For years, the standard advice for fast web pages was: bundle scripts into one file, combine images into sprites, spread assets across several domains. That advice wasn't superstition. It worked around how HTTP/1.1 uses connections. This article shows why it existed, why HTTP/2 made most of it unnecessary, and, more importantly for backend work, how the same ideas decide whether a service is fast or falls over under load.

[The previous article](info:dns-tcp-tls) showed that a new HTTPS connection costs two round trips before a request can even be sent. Everything here is about paying that cost as rarely as possible.

## HTTP/1.1: one request at a time

HTTP/1.1 is a text protocol. On one connection, the client sends a request and waits for the whole response before it sends the next. A slow response holds up everything queued behind it. This is called **head-of-line blocking**.

Browsers work around it by opening several connections to the same host, about six. That gives six parallel downloads and no more. So developers reduced the number of requests (bundling, sprites) or invented extra host names to get more than six (**domain sharding**).

**Keep-alive** is the other half. Without it, every request would pay for DNS, TCP and TLS again. With it, the connection stays open after a response and carries the next request. HTTP/1.1 keeps connections alive by default; a side that wants to close sends `Connection: close`.

## What keep-alive buys

Let's measure it. A tiny server that answers `ok`, using the JDK's built-in HTTP server, with an optional delay we'll use later. Save `OkServer.java`:

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.util.concurrent.Executors;

public class OkServer {
    public static void main(String[] args) throws Exception {
        long delayMs = args.length > 0 ? Long.parseLong(args[0]) : 0;
        var server = HttpServer.create(new InetSocketAddress(8080), 1024);
        server.createContext("/", exchange -> {
            try {
                Thread.sleep(delayMs);                       // pretend to do work
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
            byte[] body = "ok".getBytes();
            exchange.sendResponseHeaders(200, body.length);
            try (var out = exchange.getResponseBody()) {
                out.write(body);
            }
        });
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println("listening on 8080, delay " + delayMs + " ms");
    }
}
```

And a client that sends 2,000 requests one after another, first closing the connection after each, then reusing it. Save `KeepAlive.java`:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;

public class KeepAlive {
    public static void main(String[] args) throws Exception {
        // Let us send "Connection: close", which HttpClient normally reserves for itself.
        System.setProperty("jdk.httpclient.allowRestrictedHeaders", "connection");
        var client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
        var uri = URI.create("http://localhost:8080/");

        var closeEach = HttpRequest.newBuilder(uri).header("Connection", "close").build();
        var reuse = HttpRequest.newBuilder(uri).build();

        run(client, closeEach, 200);                    // warm up the JVM, not measured
        run(client, reuse, 200);
        System.out.println("new connection each time: " + run(client, closeEach, 2000) + " ms");
        System.out.println("keep-alive:               " + run(client, reuse, 2000) + " ms");
    }

    static long run(HttpClient client, HttpRequest request, int n) throws Exception {
        long start = System.nanoTime();
        for (int i = 0; i < n; i++) {
            client.send(request, HttpResponse.BodyHandlers.discarding());
        }
        return (System.nanoTime() - start) / 1_000_000;
    }
}
```

Run both in the Linux lab from [Processes, file descriptors and system calls](info:processes-syscalls), the server in the background:

```bash
java OkServer.java &
java KeepAlive.java
```

A typical run, once the server was warm:

```
new connection each time: 516 ms
keep-alive:               195 ms
```

Opening a connection per request made the same work about 2.5 times slower, and this is on `localhost`, where a round trip takes microseconds. Over a real network each new connection also costs one round trip for TCP, and one more for TLS: 200 ms per request to a server 100 ms away.

Now look at what the closed connections left behind:

```bash
ss -tan | grep -c TIME-WAIT
```

```
1940
```

Almost one per closed connection. After a TCP connection closes, the side that closed first keeps a record of it in the `TIME-WAIT` state for a while (60 seconds on Linux), so that late packets from the old connection can't be mistaken for a new one. Here the server closed first, so the entries are on its side:

```
Recv-Q Send-Q      Local Address:Port        Peer Address:Port
0      0      [::ffff:127.0.0.1]:8080  [::ffff:127.0.0.1]:35836
```

Each entry also holds a client port. A client that opens and closes thousands of connections a second toward one server can run out of local ports, and new connections then fail. That's a real production outage, and keep-alive prevents it.

## HTTP/2: many requests on one connection

HTTP/2 keeps one connection per host but splits traffic into small binary **frames**, each tagged with a stream number. Many requests and responses travel over the connection at once, interleaved: they're **multiplexed**. HTTP/2 also compresses repeated headers (HPACK), which matters because cookies and `Authorization` headers are sent with every request.

The consequences for web pages: bundling matters less, sprites are unnecessary, and domain sharding hurts, because each extra host name means another connection paying its own handshakes.

Java's `HttpClient` asks for HTTP/2 by default and falls back to HTTP/1.1 when the server doesn't support it. Check what was negotiated with `response.version()`. Save `Versions.java`:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;

public class Versions {
    public static void main(String[] args) throws Exception {
        var client = HttpClient.newHttpClient();         // prefers HTTP/2 by default
        for (String url : new String[] {"https://www.cloudflare.com/", "http://localhost:8080/"}) {
            var response = client.send(HttpRequest.newBuilder(URI.create(url)).build(),
                    HttpResponse.BodyHandlers.discarding());
            System.out.println(url + " -> " + response.version() + ", alt-svc: "
                    + response.headers().firstValue("alt-svc").orElse("(none)"));
        }
    }
}
```

```
https://www.cloudflare.com/ -> HTTP_2, alt-svc: h3=":443"; ma=86400
http://localhost:8080/ -> HTTP_1_1, alt-svc: (none)
```

Over HTTPS, the two sides agree on HTTP/2 during the TLS handshake. The JDK's built-in server only speaks HTTP/1.1, so the client fell back.

HTTP/2 has one remaining weakness. It still runs on TCP, which delivers bytes strictly in order. If one packet is lost, TCP holds back everything after it, including data for unrelated streams, until the lost packet is resent. The head-of-line blocking moved from HTTP down into TCP.

## HTTP/3: the same idea on QUIC

HTTP/3 runs on **QUIC**, a protocol built on UDP that does its own reliability and includes TLS 1.3. Its streams are independent, so a lost packet delays only its own stream. A new connection needs one round trip instead of two (TCP and TLS are combined), and a QUIC connection survives a phone switching from Wi-Fi to mobile data.

Clients usually discover HTTP/3 through the `Alt-Svc` header you saw above, `h3=":443"`, and switch on later requests, so a first visit is often HTTP/2. In DevTools, right-click the Network column headers and enable **Protocol** to see `h2` and `h3`. On the Java side, `HttpClient` gained opt-in HTTP/3 support in JDK 26; HTTP/2 remains its default.

## CORS preflight: a round trip people forget

When a page calls an API on another origin with a non-simple request (JSON with an `Authorization` header, say), the browser first sends an `OPTIONS` **preflight** request and waits for permission. That's an extra full round trip before the real call. The server can let the browser cache the permission with the `Access-Control-Max-Age` header. Many slow web apps pay for a preflight on every API call without anyone noticing. [CORS](https://balaji1202.github.io/java.info/cors.html) covers the Spring configuration; in [A TCP server and an HTTP parser](info:tcp-server-http-parser) you'll answer a preflight by hand.

## Connection pools

Your services are clients too. They call databases and other APIs, and pay the same handshake costs. A **connection pool** keeps a set of open connections and lends them out. `HttpClient` keeps an internal pool of idle HTTP/1.1 connections per host (and one multiplexed connection for HTTP/2), and a database pool like HikariCP does the same for JDBC; [Connection pools](https://balaji1202.github.io/java.info/connection-pool.html) shows its settings.

Every pool has the same four settings:

- **maximum size**: how many connections at most,
- **idle timeout**: close connections unused for a while,
- **acquire timeout**: how long a caller waits for a free connection,
- **what happens when it's exhausted**: wait, or fail.

How big should a pool be? Use **Little's Law**: the number of requests in progress equals the arrival rate times the time each one takes. If you handle 100 requests per second and each holds a connection for 200 ms, you need 100 × 0.2 = **20 connections in use** on average, plus headroom for bursts. Turned around: a pool of 10 connections held for 200 ms each can serve at most 10 / 0.2 = **50 requests per second**. [Latency, throughput and queueing](info:latency-throughput-queueing) works with this law in depth.

Beyond that ceiling, requests queue for a connection, latency climbs, callers time out and retry, and the retries add more load. This is **pool exhaustion**, and it causes many real outages.

### See pool exhaustion

A pool is, at heart, a counter of available connections. We can model one with a `Semaphore` that has as many permits as the pool has connections. Restart the server with a 500 ms delay. `kill %1` stops the copy you started in the background earlier (`%1` is the shell's job number for it):

```bash
kill %1
java OkServer.java 500 &
```

Then send 20 requests at once, each of which must first take a permit. Save `PoolExhaustion.java`:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.concurrent.Executors;
import java.util.concurrent.Semaphore;

public class PoolExhaustion {
    public static void main(String[] args) throws Exception {
        int poolSize = Integer.parseInt(args[0]);
        var pool = new Semaphore(poolSize);              // at most poolSize requests in flight
        var client = HttpClient.newHttpClient();
        var request = HttpRequest.newBuilder(URI.create("http://localhost:8080/")).build();

        long start = System.nanoTime();
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < 20; i++) {
                executor.submit(() -> {
                    pool.acquire();                       // wait for a free "connection"
                    try {
                        return client.send(request, HttpResponse.BodyHandlers.discarding());
                    } finally {
                        pool.release();
                    }
                });
            }
        }                                                 // close() waits for all 20 tasks
        System.out.printf("pool %d: 20 requests took %d ms%n", poolSize, (System.nanoTime() - start) / 1_000_000);
    }
}
```

Predict before you run it. With 2 connections, 20 requests of 0.5 s each go 2 at a time: 10 batches, about 5 seconds.

```bash
java PoolExhaustion.java 2
java PoolExhaustion.java 20
```

```
pool 2: 20 requests took 5154 ms
pool 20: 20 requests took 566 ms
```

Nothing about the server changed, only the pool. With 2 connections, the last request waited 4.5 seconds for a connection and spent 0.5 seconds being served. From the outside it looks like a slow server; the server was idle most of the time.

```warn header="Idle timeouts must be shorter than the network's"
Load balancers, NAT gateways and firewalls silently drop connections that stay idle for too long, often after 60 to 350 seconds depending on the product. If your pool keeps an idle connection longer than that, the next request goes out on a dead connection and fails with "connection reset". Set the pool's idle timeout (or maximum connection lifetime) **below** the shortest idle timeout anywhere on the path.
```

## Summary

- HTTP/1.1 sends one request at a time per connection; browsers open about six connections per host.
- Keep-alive reuses connections. Without it, every request pays the handshakes again and leaves a `TIME-WAIT` entry holding a port.
- HTTP/2 multiplexes many requests over one connection and compresses headers; `HttpClient` uses it by default when the server supports it.
- HTTP/3 runs on QUIC over UDP, so one lost packet no longer stalls every stream.
- CORS preflights add a round trip; `Access-Control-Max-Age` lets the browser cache them.
- Size pools with Little's Law: connections in use = request rate × time each connection is held. Beyond the pool's ceiling, requests queue and latency climbs.
- Keep pool idle timeouts shorter than any load balancer's or firewall's.
