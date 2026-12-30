The changes to `EgressProxy`, with a single run registered at startup for testing (a real supervisor would register and remove runs over a local API):

```java
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Set;

public class RunAwareProxy {
    // per-run policy: the supervisor registers a random token for each run with that run's allow-list
    record RunPolicy(String run, String tenant, Set<String> allowed) {}
    static final java.util.Map<String, RunPolicy> RUNS = new java.util.concurrent.ConcurrentHashMap<>();

    public static void main(String[] args) throws IOException {
        RUNS.put(System.getenv("RUN_TOKEN"), new RunPolicy("run-17", "acme", Set.of("api.osv.dev")));
        try (var server = new ServerSocket(3128, 50, InetAddress.getLoopbackAddress())) {
            System.out.println("egress proxy on 127.0.0.1:3128");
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
            RunPolicy policy = null;
            for (String h = in.readLine(); h != null && !h.isEmpty(); h = in.readLine()) {
                if (h.regionMatches(true, 0, "Proxy-Authorization: Basic ", 0, 27)) {
                    String userPass = new String(java.util.Base64.getDecoder().decode(h.substring(27).trim()));
                    policy = RUNS.get(userPass.substring(userPass.indexOf(':') + 1));   // the token is the password
                }
            }
            if (policy == null) {
                client.getOutputStream().write(("HTTP/1.1 407 Proxy Authentication Required\r\n"
                        + "Proxy-Authenticate: Basic realm=\"egress\"\r\nContent-Length: 0\r\n\r\n").getBytes());
                log("DENY", "unknown run (" + requestLine + ")");
                return;
            }
            String[] parts = requestLine == null ? new String[0] : requestLine.split(" ");
            if (parts.length != 3 || !parts[0].equals("CONNECT")) {
                refuse(client, 405, "only CONNECT (TLS) is allowed", requestLine);
                return;
            }
            String host = parts[1].substring(0, parts[1].lastIndexOf(':')).toLowerCase();
            int port = Integer.parseInt(parts[1].substring(parts[1].lastIndexOf(':') + 1));
            if (!policy.allowed().contains(host) || port != 443) {
                refuse(client, 403, "destination not allowed", policy.run() + " " + parts[1]);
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
                log("ALLOW", policy.run() + "/" + policy.tenant() + " " + parts[1] + " -> " + target.getHostAddress());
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

```bash
export RUN_TOKEN=$(openssl rand -hex 16)
java RunAwareProxy.java &
curl -x http://127.0.0.1:3128 -sS -o /dev/null https://api.osv.dev/v1/vulns/GHSA-jfh8-c2jp-5v3q                    # no token
curl -x http://127.0.0.1:3128 -U "run:$RUN_TOKEN" -sS -o /dev/null -w '%{http_code}\n' https://api.osv.dev/v1/vulns/GHSA-jfh8-c2jp-5v3q
curl -x http://127.0.0.1:3128 -U "run:$RUN_TOKEN" -sS -o /dev/null https://repo.maven.apache.org/                  # not in this run's list
curl -x http://127.0.0.1:3128 -U "run:wrong" -sS -o /dev/null https://api.osv.dev/
```

```
curl: (56) CONNECT tunnel failed, response 407
200
curl: (56) CONNECT tunnel failed, response 403
curl: (56) CONNECT tunnel failed, response 407
```

```
DENY unknown run (CONNECT api.osv.dev:443 HTTP/1.1)
ALLOW run-17/acme api.osv.dev:443 -> 142.250.134.121
DENY run-17 repo.maven.apache.org:443 (destination not allowed)
DENY unknown run (CONNECT api.osv.dev:443 HTTP/1.1)
```

The token is a credential, but a deliberately weak one: it only lets the run do what its own policy already allows, it dies with the run, and a token stolen from one run can't widen another's access. Compare tokens with `MessageDigest.isEqual` if you look them up any other way than by map key, and remove the run's entry when it finishes so old tokens stop working.
