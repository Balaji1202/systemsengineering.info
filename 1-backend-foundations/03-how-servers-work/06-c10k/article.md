# The C10k problem

Think of a chat app, a live dashboard, or a page that streams an AI model's answer. Every open browser tab holds a **long-lived connection** to your servers, a WebSocket or an event stream, and most of the time nothing travels over it. A product with 100,000 users online needs servers that can hold 100,000 open connections, most of them idle.

In the late 1990s servers couldn't, and the challenge got a name: the **C10k problem**, handling ten thousand concurrent connections on one machine. The answer is the foundation of nginx, Node, Netty, Go and Java's virtual threads. This article takes a Java echo server through three designs, holds 10,000 connections against each, and then pushes it past its limits to see how it fails.

## Why the obvious design struggles

The obvious design is a **thread per connection**, as in [A TCP server and an HTTP parser](info:tcp-server-http-parser) but with ordinary platform threads. It's simple to write: each client gets a thread that reads, thinks and writes in plain sequential code. As connections grow, it gets expensive:

- Each platform thread has its own stack, 1 MB of reserved address space by default, and real memory for whatever part of it is used.
- The kernel has to schedule thousands of threads, saving and restoring state each time it switches.
- The kernel and the JVM limit how many threads can exist at all.

And most of those threads do nothing: they're blocked in `read`, waiting for a client that has nothing to say. You pay full price for idle waiting.

## Let the kernel say who is ready

The better design is one thread, or a few, that watches **all** connections and acts only on the ones that have data. The question is how to watch efficiently. Linux has three generations of system calls for it:

- **`select`**: you hand the kernel a set of file descriptors and it tells you which are ready. It's limited to 1,024 descriptors, and every call scans the whole set, so the cost grows with the number of connections even when only one is active.
- **`poll`**: removes the 1,024 limit, but still scans everything on every call.
- **`epoll`**: you register descriptors with the kernel once (`epoll_ctl`), then call `epoll_wait`, which returns **only the ready ones**. Cost grows with activity, not with the number of open connections. 100,000 idle connections cost almost nothing per call.

macOS and the BSDs have the same idea in `kqueue`; Windows has IOCP. Java's `Selector` uses `epoll` on Linux and `kqueue` on macOS. You already saw one: the `anon_inode:[eventpoll]` file descriptor inside `jwebserver` in [Processes, file descriptors and system calls](info:processes-syscalls). (Our `strace` there showed only five calls; without the `-e trace=` filter you'd also see its `epoll_ctl` and `epoll_wait` calls.)

So the answer to C10k wasn't faster threads. It was to stop dedicating a thread to a connection that's only waiting.

## Three designs for one echo server

Java lets you choose, which makes it a good place to compare:

1. **A platform thread per connection.** Simple; every thread is an OS thread.
2. **A virtual thread per connection.** The same code. [Virtual threads](https://balaji1202.github.io/java.info/virtual-threads.html) that block on a socket are parked by the JVM, which waits for all of them with one `epoll` underneath.
3. **One selector thread.** Non-blocking channels and a hand-written event loop, like the one in [Threads and event loops](info:threads-event-loops).

The first two share a program. Save `ThreadServer.java`:

```java
import java.io.IOException;
import java.net.ServerSocket;
import java.net.Socket;

public class ThreadServer {
    public static void main(String[] args) throws Exception {
        boolean virtual = args.length > 0 && args[0].equals("virtual");
        try (var server = new ServerSocket(9000, 4096)) {
            System.out.println((virtual ? "virtual" : "platform") + " threads on 9000, pid " + ProcessHandle.current().pid());
            while (true) {
                Socket client = server.accept();
                Runnable echo = () -> {
                    try (client) {
                        client.getInputStream().transferTo(client.getOutputStream());
                    } catch (IOException e) {
                        // client went away
                    }
                };
                if (virtual) {
                    Thread.startVirtualThread(echo);
                } else {
                    new Thread(echo).start();
                }
            }
        }
    }
}
```

The second argument of `ServerSocket(9000, 4096)` is the **backlog**: how many connections the kernel may hold ready before we `accept` them.

The selector version. Save `NioServer.java`:

```java
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.ByteBuffer;
import java.nio.channels.SelectionKey;
import java.nio.channels.Selector;
import java.nio.channels.ServerSocketChannel;
import java.nio.channels.SocketChannel;

public class NioServer {
    public static void main(String[] args) throws Exception {
        var selector = Selector.open();
        var server = ServerSocketChannel.open();
        server.bind(new InetSocketAddress(9000), 4096);
        server.configureBlocking(false);
        server.register(selector, SelectionKey.OP_ACCEPT);
        var buffer = ByteBuffer.allocate(8192);              // one buffer shared by every connection
        System.out.println("selector on 9000, pid " + ProcessHandle.current().pid());

        while (true) {
            selector.select();                               // sleep until the kernel says something is ready
            var keys = selector.selectedKeys().iterator();
            while (keys.hasNext()) {
                SelectionKey key = keys.next();
                keys.remove();
                if (key.isAcceptable()) {
                    SocketChannel client = server.accept();
                    if (client == null) continue;
                    client.configureBlocking(false);
                    client.register(selector, SelectionKey.OP_READ);
                } else if (key.isReadable()) {
                    var client = (SocketChannel) key.channel();
                    buffer.clear();
                    int n;
                    try {
                        n = client.read(buffer);
                    } catch (IOException e) {
                        n = -1;
                    }
                    if (n < 0) {                             // the client closed (or broke) the connection
                        key.cancel();
                        client.close();
                        continue;
                    }
                    buffer.flip();
                    while (buffer.hasRemaining()) {
                        client.write(buffer);                // shortcut: see the warning below
                    }
                }
            }
        }
    }
}
```

`selector.select()` is `epoll_wait`: the thread sleeps until at least one channel is ready, then handles only those. One thread, one buffer, any number of connections.

```warn header="The selector loop must never block"
`while (buffer.hasRemaining()) client.write(buffer)` is a shortcut. On a non-blocking channel, `write` returns 0 when the client's receive window is full, so for a slow client this line spins and stalls every other connection. A real server registers `OP_WRITE`, keeps a per-connection queue of unsent bytes, and writes them when the kernel says the socket is writable. The same rule covers everything else: a database call or a long computation inside the selector loop freezes every connection. That bookkeeping is why people use Netty rather than writing selector loops by hand.
```

## Hold 10,000 connections

A client that opens connections and holds them. Save `Hold.java`:

```java
import java.net.Socket;
import java.util.ArrayList;

public class Hold {
    public static void main(String[] args) throws Exception {
        int n = Integer.parseInt(args[0]);
        long holdMs = args.length > 1 ? Long.parseLong(args[1]) : 5000;
        var connections = new ArrayList<Socket>();
        for (int i = 0; i < n; i++) {
            try {
                connections.add(new Socket("localhost", 9000));
            } catch (Exception e) {
                System.out.println("failed at connection " + i + " -> " + e);
                break;
            }
        }
        System.out.println("holding " + connections.size() + " connections open");
        Thread.sleep(holdMs);
    }
}
```

In the Linux lab, compile everything once with `javac -d out *.java`, start one server with `java -Xmx512m -cp out ThreadServer` (or `ThreadServer virtual`, or `NioServer`), and run `java -cp out Hold 10000 8000` against it. While the client holds its connections, sample the server from a second terminal, after setting `PID` to the number it printed (`PID=1234`):

```bash
ls /proc/$PID/task | wc -l          # threads
grep VmRSS /proc/$PID/status        # resident memory
ls /proc/$PID/fd | wc -l            # file descriptors
```

Measured in a Linux container on a 10-core laptop:

| Design | Threads before → during | Resident memory before → during | Client |
|---|---|---|---|
| Platform thread per connection | 18 → **10,028** | 43 → **783 MB** | held 10,000 |
| Virtual thread per connection | 18 → **36** | 73 → **341 MB** | held 10,000 |
| NIO selector | 18 → **18** | 43 → **63 MB** | held 10,000 |

All three servers had 10,000 more file descriptors, one per connection. Read the table carefully:

- **All three worked.** Thread-per-connection isn't impossible at 10,000; it's **expensive**: about 74 KB of resident memory per platform thread here, and a scheduler juggling ten thousand sleeping threads. At 100,000 it stops being practical.
- **Virtual threads** cut the thread count to a handful of carriers and pollers. Memory still grew by about 27 KB per connection. Part of that is the 16 KB buffer that `transferTo` allocates for each connection: per-connection state costs memory in every design.
- **The selector** kept memory almost flat, because one buffer serves every connection.

These are idle connections on one machine, and memory numbers vary between runs. Active connections, larger messages and TLS change the picture: measure your own workload.

## The limits you hit first

Before CPU becomes the problem, a many-connection server usually runs into one of these:

| Limit | What it is | Check with |
|---|---|---|
| File descriptors per process | Every connection is an fd; a shell's soft limit is often 1,024 on Linux and 256 on macOS | `ulimit -n` |
| Listen backlog | Connections the kernel holds ready until `accept`; capped by the kernel | `cat /proc/sys/net/core/somaxconn` (4,096 here); `sysctl kern.ipc.somaxconn` on macOS |
| Ephemeral ports | The range of local ports a client machine uses for outgoing connections | `cat /proc/sys/net/ipv4/ip_local_port_range` (32768 to 60999 by default; 65535 in this container) |
| Memory | Kernel buffers per socket, plus your own per-connection objects | `ss -tm`, and the measurements above |

Platform threads add their own limits: thread stacks (`-Xss`) and the kernel's cap on threads per user. And the JVM itself holds a few file descriptors, so leave headroom in `ulimit -n`.

## The client runs out

Keep a server running (`NioServer` is fine; its own limit is the default). In a shell with a lower limit, the client fails first:

```bash
ulimit -n 1024
java -cp out Hold 3000
```

```
failed at connection 1019 -> java.net.SocketException: Too many open files
holding 1019 connections open
```

1,019, not 1,024: the JVM already held a few descriptors for its own files.

## The server runs out

Now limit the server instead. Stop the server you left running, then start the virtual-thread server in a restricted shell, and hold 3,000 connections from a normal one:

```bash
bash -c 'ulimit -n 1024; exec java -cp out ThreadServer virtual' &
java -cp out Hold 3000
```

The server died:

```
Exception in thread "main" java.io.IOException: Too many open files
	at java.base/sun.nio.ch.Net.accept(Native Method)
	at java.base/sun.nio.ch.NioSocketImpl.accept(NioSocketImpl.java:751)
	at java.base/java.net.ServerSocket.implAccept(ServerSocket.java:593)
	...
```

In Java, a failing `accept` throws. If the exception escapes the loop, the loop ends, and with it the server, for every connected client. The selector version dies the same way. The tempting fix, catching the exception and `continue`-ing at once, is worse: `accept` keeps failing, the loop spins at 100% CPU, and it writes an error line on every turn.

The right pattern is to catch it, back off briefly, and limit how often you log it. Save `SafeServer.java`:

```java
import java.io.IOException;
import java.net.ServerSocket;
import java.net.Socket;

public class SafeServer {
    public static void main(String[] args) throws Exception {
        try (var server = new ServerSocket(9000, 4096)) {
            long lastLog = 0;
            long failures = 0;
            while (true) {
                Socket client;
                try {
                    client = server.accept();
                } catch (IOException e) {                  // for example "Too many open files"
                    failures++;
                    long now = System.currentTimeMillis();
                    if (now - lastLog >= 1000) {           // log at most once a second
                        System.err.println("accept failed (" + failures + " so far): " + e.getMessage());
                        lastLog = now;
                    }
                    Thread.sleep(10);                      // back off: don't die, don't spin
                    continue;
                }
                Thread.startVirtualThread(() -> {
                    try (client) {
                        client.getInputStream().transferTo(client.getOutputStream());
                    } catch (IOException e) {
                        // client went away
                    }
                });
            }
        }
    }
}
```

Stop the crashed server's shell job if it's still listed (`jobs`), then run the same experiment against this one:

```bash
bash -c 'ulimit -n 1024; exec java -cp out SafeServer' &
java -cp out Hold 3000 4000
```

```
holding 3000 connections open
```

The client says all 3,000 connections succeeded. On the server, during the hold:

```bash
ls /proc/$PID/fd | wc -l                 # 1024
ss -ltn 'sport = :9000'
```

```
State  Recv-Q Send-Q Local Address:Port Peer Address:Port
LISTEN 488    4096               *:9000            *:*
```

The server holds exactly 1,024 descriptors and stays alive at about 7% CPU, logging one line a second:

```
accept failed (1 so far): Too many open files
accept failed (90 so far): Too many open files
accept failed (189 so far): Too many open files
```

And `Recv-Q` shows hundreds of connections waiting in the backlog. That explains the client's view: **the kernel completes the TCP handshake and queues the connection before the program calls `accept`**. From the client's side, `connect` succeeded. From the program's side, the connection doesn't exist yet, and nobody will read what the client sends. In an overload, clients don't see clean errors; they see requests that hang until they time out.

## Following one request all the way down

You can now follow a browser's `fetch()` to a Java server and back, through everything in this chapter:

1. The browser asks DNS for the server's address, unless it's cached ([DNS, TCP and TLS](info:dns-tcp-tls)).
2. It opens a TCP connection: SYN, SYN-ACK, ACK, one round trip.
3. It performs the TLS handshake and checks the certificate chain, another round trip.
4. If the request needs it, a CORS preflight `OPTIONS` goes first ([HTTP versions, keep-alive and connection pools](info:http-versions)).
5. The server's kernel completes the handshake and queues the connection in the listen backlog. `accept` returns a new file descriptor ([Processes, file descriptors and system calls](info:processes-syscalls)).
6. `epoll` reports the socket readable. Depending on the design, it wakes a selector thread, or the JVM unparks the virtual thread blocked in `read`, or the kernel wakes the platform thread directly (this article).
7. The server buffers bytes until it has the request line, the headers and the body ([A TCP server and an HTTP parser](info:tcp-server-http-parser)).
8. It writes the status line, headers and body to the same descriptor, and keeps the connection open for the next request.
9. The browser's next request on that connection skips steps 1 to 3.

## Summary

- C10k: one machine holding very many connections, most of them idle.
- `select` and `poll` scan every descriptor on each call; `epoll` (and `kqueue`) return only the ready ones, so cost follows activity.
- A platform thread per connection works at 10,000 but costs a thread and its stack per idle client; virtual threads and selectors don't.
- Per-connection state (buffers, objects) costs memory in every design: measure bytes per connection and multiply.
- File descriptors, the listen backlog, ephemeral ports and memory run out before CPU.
- A failing `accept` throws in Java: catch it, back off, rate-limit the log. Never let it end the loop, never spin.
- The kernel accepts connections into the backlog before your code does, so an overloaded server looks like hanging requests, not errors.
