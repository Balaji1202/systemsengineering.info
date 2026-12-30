deep: true

---

# Certificate rotation

This is a deep dive: it builds on [mutual TLS](info:mtls) by rotating a server's certificate while traffic flows, and looks at the design decisions behind automatic certificate issuance. You can skip it and continue with [secrets management](info:secrets-management).

Short-lived certificates are safe only if one fact holds: a certificate can be replaced **while requests are flowing**, with no errors and no restart. If that isn't true, nobody will dare use short lifetimes, and you're back to one-year certificates and a yearly outage.

## Swapping the certificate under a running server

Java's TLS stack asks a **key manager** for the certificate and private key during each handshake. So the trick is a key manager that delegates to whichever real key manager is current, and lets us swap the current one atomically. New handshakes pick up the new certificate; nothing restarts.

To have a second certificate, issue `server-v2.p12` for `localhost` from the same CA. In the lab directory from [mutual TLS](info:mtls), load the `issue` function from `make-certs.sh` into your shell and call it once more:

```bash
export KEYSTORE_PASSWORD=pick-a-lab-password     # the one you used for make-certs.sh
P="$KEYSTORE_PASSWORD"
eval "$(sed -n '/^issue() {/,/^}/p' make-certs.sh)"
issue server-v2.p12 localhost "san=dns:localhost" -ext eku=serverAuth -validity 30
```

Then this program starts an HTTPS server with the rotating key manager, opens one **long-lived** client connection, sends 200 requests each on a **fresh** connection with the swap after request 100, and finally uses the long-lived connection again:

```java
import com.sun.net.httpserver.*;

import javax.net.ssl.*;
import java.io.FileInputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.security.KeyStore;
import java.security.Principal;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.atomic.AtomicReference;

public class Rotation {
    static final char[] PW = System.getenv("KEYSTORE_PASSWORD").toCharArray();
    static final int PORT = Integer.parseInt(System.getenv().getOrDefault("PORT", "8444"));

    // hands out whichever key manager is current; every NEW handshake asks again
    static class RotatingKeyManager extends X509ExtendedKeyManager {
        final AtomicReference<X509ExtendedKeyManager> current;
        RotatingKeyManager(X509ExtendedKeyManager first) { current = new AtomicReference<>(first); }
        void rotate(X509ExtendedKeyManager next) { current.set(next); }

        public String chooseEngineServerAlias(String t, Principal[] i, SSLEngine e) { return current.get().chooseEngineServerAlias(t, i, e); }
        public String chooseServerAlias(String t, Principal[] i, Socket s) { return current.get().chooseServerAlias(t, i, s); }
        public String chooseEngineClientAlias(String[] t, Principal[] i, SSLEngine e) { return current.get().chooseEngineClientAlias(t, i, e); }
        public String chooseClientAlias(String[] t, Principal[] i, Socket s) { return current.get().chooseClientAlias(t, i, s); }
        public String[] getServerAliases(String t, Principal[] i) { return current.get().getServerAliases(t, i); }
        public String[] getClientAliases(String t, Principal[] i) { return current.get().getClientAliases(t, i); }
        public X509Certificate[] getCertificateChain(String a) { return current.get().getCertificateChain(a); }
        public PrivateKey getPrivateKey(String a) { return current.get().getPrivateKey(a); }
    }

    static X509ExtendedKeyManager load(String file) throws Exception {
        KeyStore ks = KeyStore.getInstance("PKCS12");
        try (var in = new FileInputStream(file)) { ks.load(in, PW); }
        KeyManagerFactory kmf = KeyManagerFactory.getInstance("PKIX");
        kmf.init(ks, PW);
        return (X509ExtendedKeyManager) kmf.getKeyManagers()[0];
    }

    static SSLContext clientContext() throws Exception {
        KeyStore ts = KeyStore.getInstance("PKCS12");
        try (var in = new FileInputStream("trust.p12")) { ts.load(in, PW); }
        TrustManagerFactory tmf = TrustManagerFactory.getInstance("PKIX");
        tmf.init(ts);
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(null, tmf.getTrustManagers(), null);
        return ctx;
    }

    static String serial(HttpResponse<?> r) throws Exception {
        var cert = (X509Certificate) r.sslSession().orElseThrow().getPeerCertificates()[0];
        return cert.getSerialNumber().toString(16);
    }

    public static void main(String[] args) throws Exception {
        var km = new RotatingKeyManager(load("server.p12"));
        SSLContext serverCtx = SSLContext.getInstance("TLS");
        serverCtx.init(new KeyManager[]{km}, null, null);
        HttpsServer server = HttpsServer.create(new InetSocketAddress("localhost", PORT), 0);
        server.setHttpsConfigurator(new HttpsConfigurator(serverCtx));
        server.createContext("/", ex -> { ex.sendResponseHeaders(200, -1); ex.close(); });
        server.start();

        SSLContext clientCtx = clientContext();
        var uri = URI.create("https://localhost:" + PORT + "/");
        HttpClient longLived = HttpClient.newBuilder().sslContext(clientCtx).build();   // keeps its connection open
        System.out.println("long-lived connection, first request: serial " + serial(longLived.send(
                HttpRequest.newBuilder(uri).build(), HttpResponse.BodyHandlers.discarding())));

        Map<String, Integer> seen = new TreeMap<>();
        int failures = 0;
        for (int i = 1; i <= 200; i++) {
            if (i == 101) km.rotate(load("server-v2.p12"));          // "renewal": no restart
            try (HttpClient fresh = HttpClient.newBuilder().sslContext(clientCtx).build()) {
                var r = fresh.send(HttpRequest.newBuilder(uri).build(), HttpResponse.BodyHandlers.discarding());
                seen.merge(serial(r), 1, Integer::sum);
            } catch (Exception e) {
                failures++;
            }
        }
        System.out.println("fresh connections by certificate serial: " + seen + ", failures: " + failures);
        System.out.println("long-lived connection, last request:  serial " + serial(longLived.send(
                HttpRequest.newBuilder(uri).build(), HttpResponse.BodyHandlers.discarding())));
        server.stop(0);
    }
}
```

```bash
java Rotation.java
```

```
long-lived connection, first request: serial c3902c9da75ae718
fresh connections by certificate serial: {a500172fe8b3c6e2=100, c3902c9da75ae718=100}, failures: 0
long-lived connection, last request:  serial c3902c9da75ae718
```

The fresh connections split exactly 100 and 100 between the old and new certificate, with no failures. But the long-lived connection **still shows the old certificate** after the rotation. TLS checks certificates at handshake time; an open connection never handshakes again. (`HttpClient` reuses one connection per host, which is why the same client kept the same session.)

So rotation is only complete once old connections are gone. Give connections a **maximum lifetime** (minutes, not days), on the server, the client or the load balancer, so old certificates actually disappear. The same applies to revoking a compromised certificate: a connection opened before you acted keeps working until it closes.

The client side rotates the same way: wrap its key manager, reload its certificate when renewed, and new connections present the new one.

## Lifetimes and when to renew

**Renew at about half the lifetime**, not at expiry. A certificate valid for 24 hours, renewed after 12, survives an issuer outage of up to 12 hours. Renew at the last minute and any hiccup in the issuer is an outage.

Shorter lifetimes make stolen certificates less valuable and force the automation to stay healthy, because it runs constantly. Longer lifetimes tolerate longer issuer outages. Hours to a few days is common for service certificates; a lab can use minutes to watch many rotations quickly.

**Backdate `notBefore`** by a minute or so. Clocks on different machines drift, and a certificate that isn't valid *yet* on a slightly slow machine fails with "not yet valid". With `keytool`, `-startdate -1m` does it.

## Where the private key lives

The service generates its own key pair and sends the issuer a **certificate signing request** (CSR): the public key plus the requested name, signed with the private key. The issuer signs and returns a certificate. The private key never leaves the service, so the CA never holds anyone's private key, and a compromised CA database leaks no keys. The `keytool -certreq` and `-gencert` steps in [mutual TLS](info:mtls) are exactly this exchange, done by hand.

## The bootstrapping problem

To get a certificate, a service must prove to the issuer who it is. But proving who you are was the certificate's job. This chicken-and-egg problem is the real heart of workload identity:

- In **Kubernetes**, the service presents a projected service-account token that the cluster signed; the issuer checks it with the cluster.
- On a **cloud VM**, it presents an instance identity document signed by the cloud provider.
- Systems like **SPIRE** (the reference implementation of SPIFFE) generalize this as *attestation*: an agent on each node checks properties of the workload (its service account, image, node) before asking for a certificate on its behalf.

The issuer's rules decide which workload may get which name. If any pod can ask for `CN=billing-service`, mTLS proves nothing.

## Rotating the CA itself

The CA certificate expires too, and it may need replacing after a compromise. Every service trusts it, so replace it with an **overlap**:

1. Create the new CA.
2. Distribute a trust bundle with **both** CAs to every service, and wait until all have it.
3. Start issuing certificates from the new CA. Services renewing at half-life will all have new certificates within one lifetime.
4. Remove the old CA from the bundle.

Skip step 2's waiting and services with only the old bundle reject every new certificate.

If the CA's **private key** is stolen, the attacker can mint a certificate for any service name. Recovery is the same four steps, done as fast as possible, plus re-issuing every certificate immediately rather than at the next renewal. Practicing that recovery once, in a test environment, is how you learn whether it takes an hour or a week. It's also why CA keys belong in a hardware security module or a managed CA service, not in a file.

## What goes wrong

- Renewing only at expiry, so one issuer hiccup is an outage.
- Rotating the file but never reloading it in the process.
- Long-lived connections that keep old certificates indefinitely.
- No `notBefore` margin, so small clock skew produces "not yet valid".
- Distributing private keys from the CA instead of signing CSRs.
- Rotating the CA without a period in which both CAs are trusted.

## Summary

- A key manager that delegates to a swappable current key manager lets a Java server change certificates with no restart and no failed requests.
- Rotation applies to new handshakes only; bound connection lifetimes so old certificates really disappear.
- Renew at about half the lifetime, and backdate `notBefore` slightly.
- Services generate their own keys and send CSRs; private keys never travel.
- Bootstrapping identity (attestation) decides who may get which name, and is the hardest part of workload identity.
- Rotate a CA with an overlap in which both are trusted; practice the compromised-CA recovery.
