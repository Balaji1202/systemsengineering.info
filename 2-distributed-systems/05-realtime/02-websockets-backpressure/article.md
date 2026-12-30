# WebSockets and backpressure

[Server-sent events](info:server-sent-events) stream from the server to the client. Sometimes the client has a lot to say too: chat messages, cursor positions in a collaborative editor, keystrokes for a remote terminal, "stop" for a running job. A **WebSocket** gives both sides one persistent connection that either can send on at any time.

WebSockets also make a classic server problem impossible to ignore: **what if the client reads more slowly than the server sends?** One slow phone on a bad network can't take messages at the rate your server produces them. Where do the extra messages go? The answer decides whether one slow client can crash a server that serves thousands. We'll build just enough of a WebSocket server to watch it happen, and compare three ways to handle it.

[WebSockets and server-sent events](https://balaji1202.github.io/java.info/websockets-sse.html) shows how to use WebSockets in Spring, including STOMP. Here we look underneath.

## The protocol in brief

A WebSocket starts as an ordinary HTTP/1.1 request asking to switch protocols:

```
GET /stream HTTP/1.1
Host: localhost:9100
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==
Sec-WebSocket-Version: 13
Origin: http://localhost:8000
```

If the server agrees, it answers `101 Switching Protocols`, with a `Sec-WebSocket-Accept` header computed from the client's key. That computation proves the server really speaks WebSocket rather than being an HTTP server that echoes headers back:

```
HTTP/1.1 101 Switching Protocols
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Accept: s3pPLMBiTxaQ9kYGzzhZRbK+xOo=
```

From then on, the same TCP connection carries **frames** in both directions. Each frame has a small header (is this the last frame of a message? what type? how long?) and a payload. The types you'll meet: text, binary, close, ping and pong. Frames from the client are **masked** with a random key, a defense against confused caching proxies; frames from the server aren't.

Because the connection begins as HTTP, it passes through the same ports, proxies and load balancers, as long as they support the upgrade.

## WebSockets in Java

The JDK includes a WebSocket **client**, `java.net.http.WebSocket`, built from `HttpClient`. It has no WebSocket **server**. In production you'd use a server that implements the Jakarta WebSocket API (Tomcat, Jetty, Undertow), Netty, or Spring on top of one of them.

A library would hide the backpressure we want to see, so we'll write a minimal server ourselves, as in [A TCP server and an HTTP parser](info:tcp-server-http-parser): the handshake, and encoding for the frames we send. It's a teaching tool for one experiment, not a server to deploy.

## Backpressure

A producer sends 500 messages a second to a client that can handle 10. The other 490 a second have to go **somewhere**:

- Into a queue in the server's memory. If the queue has no bound, memory grows until the process dies, taking every other client with it.
- Into the kernel's socket buffers. They're bounded, a few hundred KB to a few MB per connection, and when they're full, the server's `write` blocks (or, on a non-blocking channel, writes nothing).
- Nowhere: the server drops them.

**Backpressure** is any mechanism that stops the fast side from overwhelming the slow side: bounded queues, dropping, disconnecting the slow client, or slowing the producer down.

TCP has backpressure built in. A receiver advertises how much buffer space it has left (its **window**). When the client's application stops reading, its buffer fills, the window shrinks to zero, the server's send buffer fills, and the server's `write` blocks. The `java.net.http.WebSocket` client exposes this directly: it delivers messages only as fast as you ask for them with `request(n)`, and stops reading the socket when you don't. That's how our slow client will be slow.

The trap is what servers usually put **between** the producer and the socket: a per-connection queue, so that one slow client doesn't block the producer that feeds everyone. If that queue has no limit, TCP's backpressure stops at the queue.

## The experiment

The server: one producer per connection, adding a 10 KB message every 2 ms (500 a second) to that connection's **send queue**; one writer per connection, taking messages from the queue and writing them to the socket. The queue follows one of three policies when it holds 100 messages:

- `unbounded`: no limit at all,
- `drop-oldest`: throw away the oldest message to make room,
- `disconnect`: tell the client it's too slow (close code 1013, "try again later") and hang up.

After 5 seconds the server prints what happened. Save `WsServer.java`:

```java
import java.io.BufferedInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayDeque;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;

// A teaching WebSocket server for one experiment. It only sends (text and close frames);
// it never reads the client's frames. Not for production.
public class WsServer {
    enum Policy { UNBOUNDED, DROP_OLDEST, DISCONNECT }

    static final int LIMIT = 100;                     // most messages waiting per connection
    static Policy policy;

    public static void main(String[] args) throws Exception {
        policy = Policy.valueOf(args[0].toUpperCase().replace('-', '_'));
        int port = Integer.parseInt(System.getenv().getOrDefault("PORT", "9100"));
        try (var server = new ServerSocket(port)) {
            System.out.println("websocket server on " + port + ", policy " + policy);
            while (true) {
                Socket socket = server.accept();
                Thread.startVirtualThread(() -> serve(socket));
            }
        }
    }

    // ---- one connection -------------------------------------------------------------

    static final class SendQueue {                       // messages waiting to be written to one client
        private final ArrayDeque<byte[]> queue = new ArrayDeque<>();
        int peak;
        long dropped;
        boolean overflowed;

        synchronized void offer(byte[] frame) {
            if (overflowed) return;
            if (queue.size() >= LIMIT && policy != Policy.UNBOUNDED) {
                if (policy == Policy.DROP_OLDEST) {
                    queue.pollFirst();
                    dropped++;
                } else {                              // DISCONNECT
                    queue.clear();
                    queue.add(closeFrame(1013, "too slow"));
                    overflowed = true;
                    notifyAll();
                    return;
                }
            }
            queue.addLast(frame);
            peak = Math.max(peak, queue.size());
            notifyAll();
        }

        synchronized byte[] take() throws InterruptedException {
            while (queue.isEmpty()) wait();
            return queue.pollFirst();
        }
    }

    static void serve(Socket socket) {
        try (socket) {
            InputStream in = new BufferedInputStream(socket.getInputStream());
            OutputStream out = socket.getOutputStream();
            if (!handshake(in, out)) return;

            var sendQueue = new SendQueue();
            Runtime rt = Runtime.getRuntime();
            System.gc();
            long heapBefore = rt.totalMemory() - rt.freeMemory();

            // The producer: 500 messages a second, 10 KB each, whatever the client can take.
            Thread producer = Thread.startVirtualThread(() -> {
                byte[] payload = "x".repeat(10 * 1024).getBytes(StandardCharsets.US_ASCII);
                try {
                    long next = System.nanoTime();
                    while (true) {
                        sendQueue.offer(textFrame(payload));
                        next += 2_000_000;                // one message every 2 ms
                        Thread.sleep(Math.max(0, (next - System.nanoTime()) / 1_000_000));
                    }
                } catch (InterruptedException e) {
                    // connection is over
                }
            });

            // The writer: sends queued frames as fast as the socket accepts them.
            Thread writer = Thread.startVirtualThread(() -> {
                try {
                    while (true) {
                        byte[] frame = sendQueue.take();
                        out.write(frame);             // blocks while the client's TCP window is full
                        if ((frame[0] & 0x0F) == 0x8) {   // we sent a close frame: hang up
                            socket.close();
                            return;
                        }
                    }
                } catch (IOException | InterruptedException e) {
                    // socket closed
                }
            });

            // Let the experiment run for 5 seconds. A client told to leave gets 1 second
            // to read our close frame; after that we hang up on it.
            long overflowAt = 0;
            for (int tick = 0; tick < 50; tick++) {
                Thread.sleep(100);
                synchronized (sendQueue) {
                    if (sendQueue.overflowed && overflowAt == 0) overflowAt = System.nanoTime();
                }
                if (overflowAt != 0 && System.nanoTime() - overflowAt > 1_000_000_000L && !socket.isClosed()) {
                    socket.setSoLinger(true, 0);          // abort: drop unsent bytes and send a reset
                    socket.close();
                }
            }
            long heapAfter = rt.totalMemory() - rt.freeMemory();
            synchronized (sendQueue) {
                System.out.printf("%-12s peak queue %5d (%.1f MB), dropped %5d, heap growth %+d MB, %s%n",
                        policy, sendQueue.peak, sendQueue.peak * 10 / 1024.0, sendQueue.dropped,
                        (heapAfter - heapBefore) / (1024 * 1024),
                        sendQueue.overflowed ? "slow client cut off" : "slow client still connected");
            }
            producer.interrupt();
            writer.interrupt();
        } catch (Exception e) {
            System.out.println("connection failed: " + e);
        }
    }

    // ---- the protocol ---------------------------------------------------------------

    // The opening handshake is an HTTP request with "Upgrade: websocket".
    static boolean handshake(InputStream in, OutputStream out) throws Exception {
        Map<String, String> headers = new HashMap<>();
        String line = readLine(in);                  // GET /path HTTP/1.1
        while (!(line = readLine(in)).isEmpty()) {
            int colon = line.indexOf(':');
            if (colon > 0) headers.put(line.substring(0, colon).trim().toLowerCase(), line.substring(colon + 1).trim());
        }
        String key = headers.get("sec-websocket-key");
        if (key == null || !"websocket".equalsIgnoreCase(headers.get("upgrade"))) {
            out.write("HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
            return false;
        }
        // Proof that we speak WebSocket: SHA-1 of the key plus a fixed GUID, in Base64 (RFC 6455).
        byte[] sha1 = MessageDigest.getInstance("SHA-1")
                .digest((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").getBytes(StandardCharsets.US_ASCII));
        out.write(("HTTP/1.1 101 Switching Protocols\r\n"
                + "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                + "Sec-WebSocket-Accept: " + Base64.getEncoder().encodeToString(sha1) + "\r\n\r\n")
                .getBytes(StandardCharsets.US_ASCII));
        out.flush();
        return true;
    }

    // Server-to-client frames are not masked: FIN + opcode, a length, then the payload.
    static byte[] frame(int opcode, byte[] payload) {
        int n = payload.length;
        int headerLength = n < 126 ? 2 : n < 65536 ? 4 : 10;
        byte[] frame = new byte[headerLength + n];
        frame[0] = (byte) (0x80 | opcode);           // FIN bit set: this is the whole message
        if (n < 126) {
            frame[1] = (byte) n;
        } else if (n < 65536) {
            frame[1] = 126;
            frame[2] = (byte) (n >>> 8);
            frame[3] = (byte) n;
        } else {
            frame[1] = 127;
            for (int i = 0; i < 8; i++) frame[2 + i] = (byte) (n >>> (56 - 8 * i));
        }
        System.arraycopy(payload, 0, frame, headerLength, n);
        return frame;
    }

    static byte[] textFrame(byte[] utf8) { return frame(0x1, utf8); }

    static byte[] closeFrame(int code, String reason) {
        byte[] text = reason.getBytes(StandardCharsets.UTF_8);
        byte[] payload = new byte[2 + text.length];
        payload[0] = (byte) (code >>> 8);
        payload[1] = (byte) code;
        System.arraycopy(text, 0, payload, 2, text.length);
        return frame(0x8, payload);
    }

    static String readLine(InputStream in) throws IOException {
        var line = new StringBuilder();
        int b;
        while ((b = in.read()) != '\n') {
            if (b < 0) throw new IOException("closed during handshake");
            if (line.length() > 8192) throw new IOException("line too long");
            if (b != '\r') line.append((char) b);
        }
        return line.toString();
    }
}
```

The parts that matter:

- **`handshake`** reads the HTTP request with a bounded `readLine` and answers `101` with the SHA-1 proof; the GUID is fixed by RFC 6455.
- **`frame`** writes the "final frame" bit and the type, then the length in 1, 2 or 8 bytes, then the payload.
- **`SendQueue`** is the per-connection queue, and the only place the policies differ.
- **The writer** blocks in `out.write` whenever the client's TCP window is full. That's TCP's backpressure reaching our code.
- **`setSoLinger(true, 0)`** makes `close()` abort the connection: unsent bytes are thrown away and the client gets a TCP reset. More on why below.

The slow client, using the JDK's WebSocket client. It asks for one message at a time, and asks for the next only 100 ms after the previous one arrived, so it handles at most 10 a second. Save `SlowClient.java`:

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.WebSocket;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

public class SlowClient {
    public static void main(String[] args) throws Exception {
        var closed = new CountDownLatch(1);
        var timer = Executors.newSingleThreadScheduledExecutor();

        WebSocket.Listener listener = new WebSocket.Listener() {
            int messages;

            @Override
            public void onOpen(WebSocket ws) {
                ws.request(1);                            // ask for exactly one message
            }

            @Override
            public CompletionStage<?> onText(WebSocket ws, CharSequence data, boolean last) {
                if (last) messages++;
                // Pretend each message takes 100 ms to handle: at most 10 a second.
                timer.schedule(() -> ws.request(1), 100, TimeUnit.MILLISECONDS);
                return null;
            }

            @Override
            public CompletionStage<?> onClose(WebSocket ws, int code, String reason) {
                System.out.println("closed by server: " + code + " " + reason + " after " + messages + " messages");
                closed.countDown();
                return null;
            }

            @Override
            public void onError(WebSocket ws, Throwable error) {
                System.out.println("error after " + messages + " messages: " + error);
                closed.countDown();
            }
        };

        WebSocket ws = HttpClient.newHttpClient().newWebSocketBuilder()
                .buildAsync(URI.create("ws://localhost:" + System.getenv().getOrDefault("PORT", "9100") + "/stream"), listener)
                .join();
        if (!closed.await(7, TimeUnit.SECONDS)) {
            System.out.println("still connected after 7 s");
            ws.sendClose(WebSocket.NORMAL_CLOSURE, "bye").join();
        }
        timer.shutdownNow();
    }
}
```

`onText` may be called with part of a message (`last` is `false`), which is why the counter only counts complete ones. Each call consumes one unit of demand, so the client asks for one more each time.

Run each policy in turn, the server in one terminal and the client in another:

```bash
javac -d out WsServer.java SlowClient.java
java -cp out WsServer unbounded        # then: java -cp out SlowClient
java -cp out WsServer drop-oldest      # then: java -cp out SlowClient
java -cp out WsServer disconnect       # then: java -cp out SlowClient
```

Measured in the Linux lab, after 5 seconds:

```
UNBOUNDED    peak queue  2241 (21.9 MB), dropped     0, heap growth +23 MB, slow client still connected
DROP_OLDEST  peak queue   100 (1.0 MB), dropped  2140, heap growth +3 MB, slow client still connected
DISCONNECT   peak queue   100 (1.0 MB), dropped     0, heap growth +2 MB, slow client cut off
```

And on the client side, for the third run:

```
error after 25 messages: java.io.IOException: closed input
```

On macOS the third client may print `still connected after 7 s` instead. There, the reset doesn't throw away what is already in the client's receive buffer, so the client keeps reading old messages for about ten seconds (64 of them in one run) before it hits the error. Give it a longer wait than 7 seconds and you'll see the same `closed input`. The server's numbers don't depend on this.

Read the numbers:

- **Unbounded**: in 5 seconds the producer made about 2,500 messages. The client read a few dozen and the kernel's buffers absorbed a couple of hundred more; the other 2,241 waited in the server's memory. That's about 4.4 MB a second **for one client**, and it doesn't stop. A thousand slow clients would add over 4 GB a second. The server dies, and takes all its healthy clients with it.
- **Drop-oldest**: memory capped at 100 messages (1 MB). The client stays connected and always sees recent messages, but 2,140 messages were thrown away without anyone knowing which.
- **Disconnect**: memory capped too, and no message is silently lost: the client is told to go away, and can reconnect and catch up.

Notice how the slow client learned it was disconnected: not from our polite close frame with code 1013, but from an error. The close frame was queued **behind** hundreds of kilobytes already in the socket buffers, which the client would take many seconds to read. A close frame can't overtake data that's already sent, so the server gives up after a second and aborts the connection with a reset. A client must treat an abnormal close exactly like a normal one: reconnect, and resume.

## Choosing a policy

It depends on what the messages mean.

- **State where only the latest value matters**: a progress bar, a cursor position, a price ticker. Dropping old messages is fine, and **coalescing** is better: keep only the newest message per key ("progress of run 42"), so the client always gets the freshest state and the queue can never grow past the number of keys.
- **A sequence where every message matters**: events, log lines, a terminal's output, chat. Dropping would corrupt it. **Disconnect**, and let the client reconnect and resume from the last sequence number it saw, exactly as `Last-Event-ID` does in [Server-sent events](info:server-sent-events). This only works if the messages are numbered and stored somewhere the client can catch up from, which is what [Resumable streams](info:resumable-streams) builds.
- **Bulk data**: a file transfer. Don't queue at all. Let the producer block on the socket, so TCP's flow control slows it to the client's pace.
- **A mix**: important and unimportant messages on the same connection. Two queues, with different policies.

Whatever you choose, **bound everything**: queue length, message size, messages per second, connections per user and per server.

## Running WebSockets in production

A WebSocket connection is long-lived and stateful, and that shapes everything around it.

**Heartbeats.** A peer can vanish without a goodbye: a phone loses coverage, a NAT gateway forgets the connection. Without traffic, the server can hold such a **half-open** connection for hours. Send a ping every 20 to 30 seconds and close connections that don't answer with a pong in time. Pings also keep idle connections from being closed by proxies.

**Origin checks.** Browsers don't apply the same-origin policy to WebSockets: any page can open a WebSocket to your server, and the browser sends your user's cookies with the handshake. If you authenticate with cookies, check the `Origin` header during the handshake and refuse origins you don't serve. Skipping this check allows **cross-site WebSocket hijacking**.

**Authentication.** Authenticate during the handshake (a cookie, or a short-lived token), and check authorization again on every message that acts on something. A connection that stays open for hours outlives the permissions it was opened with.

**Limits on what the client sends.** Cap the size of incoming messages and their rate per connection; a client could otherwise send a 1 GB frame, or ten thousand messages a second.

**Commands, not just messages.** A `{"type":"cancel","run":42}` message is an API call. Validate it, authorize it, and make it idempotent (a repeated cancel is harmless), just as you would for `POST /runs/42/cancel`.

**Scaling.** Each connection is pinned to one server instance. When something happens that a user should see, the event must reach the instance holding that user's connection, so instances subscribe to a shared channel (Redis pub/sub, Kafka, NATS). Capacity is counted in **connections per instance**: file descriptors and memory per connection, as measured in [the C10k problem](info:c10k). Load balancers need idle timeouts longer than your ping interval. [Chat](info:chat) works through a full design.

**Deploys.** Restarting an instance drops all its connections at once, and they all reconnect at once. Drain connections gradually before shutdown, and make clients reconnect with randomized backoff (jitter) to avoid a **thundering herd**.

## Summary

- A WebSocket begins as an HTTP request with `Upgrade: websocket`, answered with `101`; then both sides send frames on the same TCP connection.
- The JDK has a WebSocket client (`java.net.http.WebSocket`, with `request(n)` flow control) but no server; use Jetty, Tomcat, Netty or Spring in production.
- Backpressure stops a fast producer from overwhelming a slow consumer. TCP provides it, but an unbounded per-connection queue cancels it out: memory grows for as long as the client is slow.
- Bound every queue. Drop or coalesce when only the latest state matters; disconnect and resume from a sequence number when every message matters.
- A close frame can't overtake buffered data; slow clients may only see an abort, and must reconnect either way.
- In production: heartbeats, origin checks, authentication at the handshake and per message, size and rate limits, pub/sub between instances, and jittered reconnects.
