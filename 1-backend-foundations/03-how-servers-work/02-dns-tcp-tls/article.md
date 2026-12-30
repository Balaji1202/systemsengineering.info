# DNS, TCP and TLS

A call from one service to another over HTTPS looks like one step: send a request, get a response. Underneath it are four: find the server's address (*DNS lookup*), open a connection (*TCP handshake*), agree on encryption (*TLS handshake*), and only then send the request and wait for the first byte. Browser developer tools draw these as bars in a request's **Timing** view. This article takes each one apart.

When your Java service calls another service with `HttpClient`, nobody draws the chart for you. If you know them, "the API is slow" turns into "each call spends 200 ms on handshakes because we open a new connection every time". That's a problem you can fix.

## DNS: from a name to an address

Computers connect to IP addresses, not names. **DNS** (the Domain Name System) turns `api.example.com` into an address.

Your machine asks a **recursive resolver**, usually run by your network or a public provider. If the resolver has no cached answer, it walks the hierarchy: the root servers point it to the `.com` servers, those point to the servers responsible for `example.com`, and those give the answer.

Every answer carries a **TTL** (time to live), in seconds, which says how long caches may keep it. Look one up in the Linux lab from [the previous article](info:processes-syscalls):

```bash
dig example.com
```

```
;; ANSWER SECTION:
example.com.		117	IN	A	172.66.147.243
example.com.		117	IN	A	104.20.23.154

;; Query time: 1 msec
```

Two addresses, each with 117 seconds left to live. Run it again and the TTL counts down: the resolver answered from its cache, in 1 ms. An uncached lookup can take tens of milliseconds or more. `dig +trace example.com` shows the walk from the root.

A TTL is a trade-off. A short one (60 seconds) lets you move a service to new addresses quickly, but causes more lookups. A long one (a day) is cheaper and faster, but a change takes up to a day to reach everyone.

```warn header="The JVM caches DNS answers too"
Java keeps successful lookups in its own cache, separate from the operating system's. By default an entry lives for 30 seconds, and failed lookups for 10. You can change this with the `networkaddress.cache.ttl` and `networkaddress.cache.negative.ttl` security properties. It matters when a service you call moves to new addresses: an old cached address keeps your client connecting to the wrong place until the entry expires.
```

## TCP: a reliable connection

**TCP** gives two machines a reliable, ordered stream of bytes. Before any data moves, the two sides perform a **three-way handshake**: the client sends SYN ("I'd like to connect"), the server answers SYN-ACK ("ready"), and the client replies ACK.

This costs one **round trip** (RTT): the time for a message to reach the server and for the answer to come back. If the server is 80 ms away, that's 80 ms before anything useful happens, however fast the server is.

You can watch the handshake with `tcpdump`, which prints the packets on a network interface. In one terminal of the lab:

```bash
tcpdump -i eth0 -nn "tcp port 80"
```

In another:

```bash
curl -s -o /dev/null http://example.com
```

The capture, shortened:

```
04:12:28.342751 Out IP 192.168.215.6.35830 > 172.66.147.243.80: Flags [S], ...
04:12:28.424804 In  IP 172.66.147.243.80 > 192.168.215.6.35830: Flags [S.], ...
04:12:28.424821 Out IP 192.168.215.6.35830 > 172.66.147.243.80: Flags [.], ack 1, ...
04:12:28.424923 Out IP ... Flags [P.], seq 1:76, ... HTTP: GET / HTTP/1.1
04:12:28.483609 In  IP ... Flags [P.], seq 1:938, ... HTTP: HTTP/1.1 200 OK
04:12:28.483735 Out IP ... Flags [F.], ...
04:12:28.536251 In  IP ... Flags [F.], ...
```

`[S]` is SYN, `[S.]` is SYN-ACK, `[.]` is a plain ACK, `[P.]` carries data, and `[F.]` is FIN, one side closing. Look at the timestamps: the SYN-ACK came back 82 ms after the SYN. That's the round trip to this server. Only after it could the `GET` go out.

TCP also retransmits lost packets and slows down when the network is congested. Those are the sources of mysterious latency spikes on bad networks.

## TLS: a private connection

For `https://`, a **TLS handshake** follows the TCP one. It has two jobs: agree on encryption keys, and let the server prove who it is.

The server proves its identity with a **certificate**, signed by a certificate authority that your operating system or JDK already trusts. The client checks that the chain of signatures leads to a trusted root, that no certificate has expired, and that the name matches the host it asked for. In its first message the client also sends the host name it wants (**SNI**, server name indication), so one IP address can serve many sites.

In TLS 1.3 the handshake takes one round trip. (TLS 1.2 needed two. Resumed connections can be shorter still.)

![A new HTTPS connection costs three round trips before the first byte](dns-tcp-tls-round-trips.svg)

See the certificate chain with `openssl`:

```bash
openssl s_client -connect example.com:443 -servername example.com </dev/null
```

Among a lot of output, you'll find the chain, from the site's own certificate up to a root, and the result:

```
 0 s:CN=example.com
   i:C=US, O=SSL Corporation, CN=Cloudflare TLS Issuing ECC CA 3
   v:NotBefore: Nov 24 23:48:34 2026 GMT; NotAfter: Feb 22 23:53:08 2027 GMT
 1 s:C=US, O=SSL Corporation, CN=Cloudflare TLS Issuing ECC CA 3
   i:C=US, O=SSL Corporation, CN=SSL.com TLS Transit ECC CA R2
...
Verification: OK
New, TLSv1.3, Cipher is TLS_AES_256_GCM_SHA384
```

`s:` is the subject (who the certificate is for) and `i:` the issuer (who signed it). Each certificate is signed by the next one up. Note the dates: this certificate is valid for three months, so the site must renew it automatically. To go further, the optional [Certificate rotation](info:cert-rotation) shows how that's done.

## Putting numbers on it

Suppose the server is 100 ms away and answers instantly. For a brand-new HTTPS connection:

| Step | Cost |
|---|---|
| TCP handshake | 100 ms (1 RTT) |
| TLS 1.3 handshake | 100 ms (1 RTT) |
| Request and first byte of the response | 100 ms (1 RTT) |
| **Time to first byte** | **about 300 ms, plus DNS** |

On a connection that is already open, you pay only the last row. That's why connection reuse ([the next article](info:http-versions)) matters so much, why CDNs put servers near users, and why `<link rel="preconnect">` exists: it tells the browser to do the first two rows early.

## Measure the phases in Java

`curl` can print the same timeline:

```bash
curl -s -o /dev/null -w "dns:%{time_namelookup} tcp:%{time_connect} tls:%{time_appconnect} ttfb:%{time_starttransfer}\n" https://example.com
```

```
dns:0.001574 tcp:0.043897 tls:0.119218 ttfb:0.168459
```

The numbers are seconds, and **cumulative** from the start: subtract to get each phase. Here DNS took 2 ms (cached), TCP 42 ms, TLS 75 ms and waiting for the first byte 49 ms.

`HttpClient` hides these phases, but we can do each step ourselves with lower-level classes. Save `Phases.java`:

```java
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

public class Phases {
    public static void main(String[] args) throws Exception {
        String host = args.length > 0 ? args[0] : "example.com";
        for (int run = 1; run <= 3; run++) {
            System.out.print("run " + run + ": ");
            measure(host);
        }
    }

    static void measure(String host) throws Exception {
        long t0 = System.nanoTime();
        InetAddress address = InetAddress.getByName(host);               // 1. DNS
        long t1 = System.nanoTime();

        Socket tcp = new Socket();
        tcp.connect(new InetSocketAddress(address, 443), 5_000);         // 2. TCP handshake
        long t2 = System.nanoTime();

        var factory = (SSLSocketFactory) SSLSocketFactory.getDefault();
        try (var tls = (SSLSocket) factory.createSocket(tcp, host, 443, true)) {
            tls.startHandshake();                                         // 3. TLS handshake
            long t3 = System.nanoTime();

            OutputStream out = tls.getOutputStream();
            out.write(("GET / HTTP/1.1\r\nHost: " + host + "\r\nConnection: close\r\n\r\n")
                    .getBytes(StandardCharsets.US_ASCII));
            out.flush();
            InputStream in = tls.getInputStream();
            in.read();                                                    // 4. first byte of the response
            long t4 = System.nanoTime();

            System.out.printf("%s %s, dns %d ms, tcp %d ms, tls %d ms, ttfb %d ms%n",
                    address.getHostAddress(), tls.getSession().getProtocol(),
                    ms(t1 - t0), ms(t2 - t1), ms(t3 - t2), ms(t4 - t3));
        }
    }

    static long ms(long nanos) { return nanos / 1_000_000; }
}
```

The `host` passed to `createSocket` is what TLS uses for SNI and for checking the certificate's name. A typical run from a laptop:

```
run 1: 104.20.23.154 TLSv1.3, dns 6 ms, tcp 89 ms, tls 258 ms, ttfb 124 ms
run 2: 104.20.23.154 TLSv1.3, dns 0 ms, tcp 50 ms, tls 71 ms, ttfb 140 ms
run 3: 104.20.23.154 TLSv1.3, dns 0 ms, tcp 80 ms, tls 87 ms, ttfb 158 ms
```

Three things to notice:

- **DNS drops to 0 ms** after the first run: the JVM's cache answered.
- **The first TLS handshake is slow**: 258 ms, against about 75 ms later. The first time, the JVM loads and compiles its cryptography code. It's a cost of a cold JVM, not of the network, and it's one reason services warm up before taking traffic.
- **TCP and TLS together are larger than the wait for the server**. The server wasn't the slow part; setting up the connection was.

Network timings vary from run to run and from place to place; run it a few times and look at the pattern rather than one number.

## When it fails

The browser often hides the cause behind "Failed to fetch". Each phase fails in its own way, and Java reports each with its own exception:

| What happened | Java | Browser | First thing to check |
|---|---|---|---|
| DNS found no address | `UnknownHostException` | `ERR_NAME_NOT_RESOLVED` | `dig name`: a typo, a missing record |
| The machine answered, but nothing listens on that port | `ConnectException: Connection refused` | `ERR_CONNECTION_REFUSED` | Is the server running, on that port? |
| No reply at all | `SocketTimeoutException: Connect timed out` | `ERR_CONNECTION_TIMED_OUT` | Firewall, security group, wrong address |
| The certificate has expired, or is for another name | `SSLHandshakeException` | `ERR_CERT_DATE_INVALID`, `ERR_CERT_COMMON_NAME_INVALID` | `openssl s_client` and the dates and names |

"Refused" and "timed out" look the same to a user and mean opposite things to an engineer. **Refused** means the packet reached the machine and its kernel replied that nothing is listening: the network works. **Timed out** means nothing came back: something is dropping your packets.

```warn header="Always set a connect timeout"
Without one, a connection attempt to an address that drops packets waits for the operating system's own limit, which on Linux is over two minutes. `new Socket(host, port)` has no connect timeout; use `connect(address, timeoutMs)`. For `HttpClient`, set `connectTimeout` on the builder, as [HttpClient](https://balaji1202.github.io/java.info/http-client.html) shows.
```

## Summary

- `fetch()` and `HttpClient` hide four phases: DNS lookup, TCP handshake, TLS handshake, then the request and the wait for the first byte.
- DNS answers are cached for their TTL, by resolvers and by the JVM (30 seconds by default).
- The TCP handshake costs one round trip; the TLS 1.3 handshake costs another. A new HTTPS connection to a server 100 ms away spends about 200 ms before the request is even sent.
- TLS checks the certificate chain, the dates and the name the client asked for (SNI).
- Measure phases with `curl -w`, `tcpdump`, `openssl s_client`, or by doing each step yourself in Java.
- Refused means nothing listens; timed out means packets are dropped. Always set a connect timeout.
