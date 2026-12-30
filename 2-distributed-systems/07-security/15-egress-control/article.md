# Egress control

Code in a sandbox can still open network connections, so a second question follows the first: **which hosts may this code talk to?** Outbound network access is how stolen data leaves, how internal services get attacked (the [SSRF](info:injection-ssrf) problem again), and how compromised code fetches its next instructions.

For most untrusted code, the right answer is **none**. For the rest, it's a **narrow allow-list, enforced by a proxy** the code can't go around.

## Default: no network

In [resource limits](info:resource-limits), the sandboxed program tried to reach the internet:

```
reach the network  exit  1  wget: can't connect to remote host (1.1.1.1): Network is unreachable
```

The container ran with `--network none`: a network namespace with only a loopback interface and no route anywhere ([namespaces](info:namespaces) explains the mechanism). Its `127.0.0.1` isn't the host's, so even services listening on the host's loopback are out of reach. This is the strongest egress policy there is, because there's nothing to misconfigure: no interface connects the sandbox to anything. Make it the default, and open a path only when a task needs one.

## When code needs the network: a proxy

Some tools legitimately need the network: fetching a package, calling one API, reading a web page. Don't open the network. Put a **control point** in the way: the sandbox gets exactly one route, to an egress proxy, and the proxy decides.

![The sandbox's only way out is the egress proxy](egress-control-proxy.svg)

The proxy:

1. **Allow-lists destinations** by host name, and by port.
2. **Resolves the name itself, refuses private and link-local addresses**, and connects to the address it checked, which closes the DNS rebinding gap from [the SSRF article](info:injection-ssrf).
3. **Knows who is asking** (which run, which tenant) and applies per-run policy and quotas.
4. **Holds credentials** for the target API and adds them, so the sandbox never sees them.
5. **Logs every request**, allowed or denied: who, where, how many bytes.
6. **Limits** rate, size and duration.

Here's the core of one: an HTTPS `CONNECT` proxy on plain sockets and virtual threads. A client asks `CONNECT api.osv.dev:443`; if the host is allowed and resolves to a public address, the proxy opens a TCP connection and pipes bytes both ways. TLS runs end to end through the tunnel, so the proxy sees the host name but not the content.

```java
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Set;

public class EgressProxy {
    static final Set<String> ALLOWED = Set.of("api.osv.dev", "repo.maven.apache.org");

    public static void main(String[] args) throws IOException {
        try (var server = new ServerSocket(3128, 50, InetAddress.getLoopbackAddress())) {
            System.out.println("egress proxy on 127.0.0.1:3128, allowed: " + ALLOWED);
            while (true) {
                Socket client = server.accept();
                Thread.ofVirtual().start(() -> handle(client));
            }
        }
    }

    static void handle(Socket client) {
        try (client) {
            client.setSoTimeout(10_000);
            var in = new BufferedReader(new InputStreamReader(client.getInputStream(), StandardCharsets.ISO_8859_1));
            String requestLine = in.readLine();                         // CONNECT api.osv.dev:443 HTTP/1.1
            for (String h = in.readLine(); h != null && !h.isEmpty(); h = in.readLine()) { }   // skip headers
            String[] parts = requestLine == null ? new String[0] : requestLine.split(" ");
            if (parts.length != 3 || !parts[0].equals("CONNECT")) {
                refuse(client, 405, "only CONNECT (TLS) is allowed", requestLine);
                return;
            }
            String host = parts[1].substring(0, parts[1].lastIndexOf(':')).toLowerCase();
            int port = Integer.parseInt(parts[1].substring(parts[1].lastIndexOf(':') + 1));
            if (!ALLOWED.contains(host) || port != 443) {
                refuse(client, 403, "destination not allowed", parts[1]);
                return;
            }
            InetAddress target = null;
            for (InetAddress a : InetAddress.getAllByName(host)) {   // resolve once, check, then use THAT address
                if (a.isLoopbackAddress() || a.isSiteLocalAddress() || a.isLinkLocalAddress()
                        || a.isAnyLocalAddress() || a.isMulticastAddress()) {
                    refuse(client, 403, "resolves to a private address " + a.getHostAddress(), parts[1]);
                    return;
                }
                if (target == null) target = a;
            }
            try (var upstream = new Socket()) {
                upstream.connect(new InetSocketAddress(target, port), 5_000);   // no second DNS lookup
                log("ALLOW", parts[1] + " -> " + target.getHostAddress());
                client.getOutputStream().write("HTTP/1.1 200 Connection established\r\n\r\n".getBytes());
                Thread up = Thread.ofVirtual().start(() -> pipe(client, upstream));
                pipe(upstream, client);
                up.join();
            }
        } catch (Exception e) {
            log("ERROR", e.toString());
        }
    }

    static void pipe(Socket from, Socket to) {
        try {
            from.getInputStream().transferTo(to.getOutputStream());
            to.shutdownOutput();
        } catch (IOException ignored) {
        }
    }

    static void refuse(Socket client, int status, String reason, String what) throws IOException {
        log("DENY", what + " (" + reason + ")");
        client.getOutputStream().write(("HTTP/1.1 " + status + " " + reason + "\r\nContent-Length: 0\r\n\r\n").getBytes());
    }

    static void log(String decision, String detail) {
        System.out.println(Instant.now() + " " + decision + " " + detail);   // in production: structured, per run and tenant
    }
}
```

Start it with `java EgressProxy.java`, and in a second terminal send requests through it with `curl -x`:

```bash
curl -x http://127.0.0.1:3128 -sS -o /dev/null -w '%{http_code}\n' https://api.osv.dev/v1/vulns/GHSA-jfh8-c2jp-5v3q
curl -x http://127.0.0.1:3128 -sS -o /dev/null https://example.com/
curl -x http://127.0.0.1:3128 -sS -o /dev/null -w '%{http_code}\n' http://example.com/
curl -x http://127.0.0.1:3128 -sS -o /dev/null https://169.254.169.254/
```

```
200
curl: (56) CONNECT tunnel failed, response 403
405
curl: (56) CONNECT tunnel failed, response 403
```

And the proxy's log:

```
2026-12-30T04:22:07.072699Z ALLOW api.osv.dev:443 -> 192.178.173.121
2026-12-30T04:22:07.623524Z DENY example.com:443 (destination not allowed)
2026-12-30T04:22:07.635434Z DENY GET http://example.com/ HTTP/1.1 (only CONNECT (TLS) is allowed)
2026-12-30T04:22:07.642533Z DENY 169.254.169.254:443 (destination not allowed)
```

One allowed destination got through; everything else was refused and recorded. The address it resolved will differ for you.

A proxy only controls traffic that goes through it. The other half of the design is the network: give the sandbox **no other route**. On Linux that means a network namespace connected only to the proxy (a veth pair and a single route), or a container network whose only reachable host is the proxy, with firewall rules (`nftables`) dropping everything else. In Kubernetes it's a NetworkPolicy, below.

## Where leaks still hide

- **DNS.** Even with HTTP blocked, a program can encode data in DNS queries: `c2VjcmV0.attacker.example`. Your resolver dutifully forwards the query to the attacker's name server. Don't give the sandbox a resolver at all: with a `CONNECT` proxy, the **proxy** resolves names. Block UDP and TCP port 53 from the sandbox.
- **Allowed hosts can carry data.** If an allowed API accepts arbitrary uploads, data can leave through it. Allow-list hosts *and paths* where you can, and prefer specific tools ("look up this package") over generic fetching.
- **Shared infrastructure on allowed hosts.** Allowing a whole cloud storage domain allows every bucket on it, including the attacker's.
- **Redirects**: a `CONNECT` tunnel carries whatever HTTP the client speaks inside it, including following redirects to other hosts through *new* tunnels, which the proxy checks again. A plain HTTP proxy must check each request itself.
- **Low-bandwidth channels** (timing, request sizes) exist. Don't try to close every one; limit what's worth stealing by keeping secrets out of the sandbox in the first place.
- **Package managers** run code from the internet. Use a private mirror with an allow-list and scanning, or build images ahead of time ([supply chain security](info:supply-chain)).

## Kubernetes: default-deny egress

In a cluster, the same policy is a NetworkPolicy on the sandbox namespace: deny all egress, then allow only the proxy. (This wasn't run for this article; it needs a cluster whose network plugin enforces NetworkPolicy, as most do. [Kubernetes](info:kubernetes) introduces the objects.)

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: sandbox-egress
  namespace: sandboxes
spec:
  podSelector: {}            # every pod in the namespace
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: egress-proxy
          podSelector:
            matchLabels:
              app: egress-proxy
      ports:
        - protocol: TCP
          port: 3128
```

With `policyTypes: [Egress]` and only this rule, sandbox pods can reach the proxy's pods on port 3128 and nothing else: not cluster DNS, not other services, not the Kubernetes API, not the node's metadata endpoint. Also block the cloud metadata address at the node level and require token-based metadata access (IMDSv2 on AWS), in case a policy is ever missing.

## Inbound

Usually nothing should connect **into** a sandbox. If a tool must expose something, such as a preview of a web app the code built, route it through an authenticated gateway on a random, short-lived address, never a published port.

## The decision table

| The code needs... | Give it |
|---|---|
| Nothing external | No network |
| To call one known API | A tool outside the sandbox, or the proxy allowing that one host |
| Packages | A pre-built image, or a vetted mirror, at build time rather than run time |
| To browse the open web | A separate, heavily isolated browser sandbox with its own policy, never the code sandbox |
| Your internal services | A purpose-built tool with narrow permissions, not network access |

## Summary

- Outbound access is how data leaves and internal services get attacked; default to no network at all.
- When code needs the network, give it one route, to an egress proxy that allow-lists hosts, resolves names itself, refuses private addresses, holds credentials, and logs everything.
- A proxy only works if the network allows nothing else: a namespace or container network routed only to it, or a default-deny NetworkPolicy.
- Watch DNS as an exfiltration channel, allowed hosts that accept uploads, shared infrastructure, and package managers.
- Nothing should connect into a sandbox except through an authenticated gateway.
