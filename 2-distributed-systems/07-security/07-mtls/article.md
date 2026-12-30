# Mutual TLS

Every `https://` request you make uses TLS, and you know what the padlock means: the connection is encrypted, and the **server** proved its identity with a certificate. [DNS, TCP and TLS](info:dns-tcp-tls) covered how. Inside a company's network, services call each other all day, and the sharper question there is about the *caller*. When the billing service calls the orders API, how does the API know it really is billing, and not any process that happens to be on the network?

**Mutual TLS** (mTLS) answers that: *both* sides present certificates.

## "It's inside our network" isn't a defense

An internal network contains compromised laptops, vulnerable containers, forgotten test servers, and people who shouldn't be there. A request from a private IP address proves nothing about who sent it. The zero-trust idea from [threat modeling](info:threat-modeling) replaces network location with **cryptographic identity** on every connection.

## How mTLS works

In ordinary TLS, the server presents a certificate chain, and the client checks that it leads to a CA it trusts and that the name it dialed is in the certificate. In mTLS, the server also **requests a client certificate** and checks it the same way: signed by a CA the server trusts for callers (usually an **internal CA**), not expired, and allowed for client use. After the handshake, the server knows the caller's identity from the certificate, with no password, API key or token in the request.

The identity is the certificate's subject, such as `CN=billing-service`, or, in larger systems, a structured name in the certificate's subject alternative name, like the SPIFFE ID `spiffe://prod.example/ns/billing/sa/billing-service`.

## Make a CA and certificates with keytool

The JDK's `keytool` is enough for a lab. This script creates an internal CA, a server certificate for `localhost`, client certificates for `billing-service` and `notifications`, an **already expired** client certificate, a certificate from an **unrelated CA**, and a trust store that holds only the internal CA:

```bash
#!/bin/bash
set -euo pipefail
P="$KEYSTORE_PASSWORD"                      # a throwaway password for this lab directory

# 1. an internal CA: a self-signed certificate allowed to sign others
keytool -genkeypair -alias ca -dname "CN=Internal CA" -ext bc:c -ext ku:c=keyCertSign,cRLSign \
        -keyalg EC -groupname secp256r1 -validity 365 -keystore ca.p12 -storepass "$P"
keytool -exportcert -alias ca -keystore ca.p12 -storepass "$P" -rfc -file ca.pem

# 2. a certificate signed by the CA: key pair, signing request, signature, import
issue() {   # issue <keystore> <common name> <extension> <more keytool -gencert args...>
    local ks=$1 cn=$2 ext=$3; shift 3
    keytool -genkeypair -alias me -dname "CN=$cn" -keyalg EC -groupname secp256r1 -keystore "$ks" -storepass "$P"
    keytool -certreq -alias me -keystore "$ks" -storepass "$P" -file me.csr
    keytool -gencert -alias ca -keystore ca.p12 -storepass "$P" -infile me.csr -outfile me.crt -rfc \
            -ext "$ext" "$@"
    keytool -importcert -noprompt -alias ca -file ca.pem -keystore "$ks" -storepass "$P"   # chain first
    keytool -importcert -alias me -file me.crt -keystore "$ks" -storepass "$P"              # then ours
    rm me.csr me.crt
}
issue server.p12        localhost       "san=dns:localhost" -ext eku=serverAuth -validity 30
issue billing.p12       billing-service "eku=clientAuth" -validity 30
issue notifications.p12 notifications   "eku=clientAuth" -validity 30
issue expired.p12       billing-service "eku=clientAuth" -validity 1 -startdate -3d

# 3. a certificate from a different, untrusted CA (self-signed here)
keytool -genkeypair -alias me -dname "CN=intruder" -keyalg EC -groupname secp256r1 \
        -validity 30 -keystore intruder.p12 -storepass "$P"

# 4. the trust store: only the internal CA
keytool -importcert -noprompt -alias ca -file ca.pem -keystore trust.p12 -storepass "$P"
```

Save it as `make-certs.sh` in an empty directory, make it executable, and run it there:

```bash
chmod +x make-certs.sh
export KEYSTORE_PASSWORD=pick-a-lab-password
./make-certs.sh
```

A few details matter:

- `-ext bc:c` makes the CA certificate a CA (basic constraints); without it, nothing it signs is trusted.
- `eku=serverAuth` and `eku=clientAuth` (extended key usage) say what each certificate may be used for, so a client certificate can't be used to impersonate a server.
- `san=dns:localhost` puts the server's name in the **subject alternative name**, which is where clients look for it. The common name alone isn't checked by modern clients.
- `-startdate -3d -validity 1` makes a certificate that expired two days ago.

The keystore password is a throwaway for a lab folder. Real private keys live in a secrets manager or a hardware module, never in a repository or an image.

You can inspect any certificate with `openssl`:

```bash
openssl pkcs12 -in server.p12 -nokeys -clcerts -passin env:KEYSTORE_PASSWORD | \
  openssl x509 -noout -subject -issuer -dates -ext subjectAltName,extendedKeyUsage
```

```
subject=CN=localhost
issuer=CN=Internal CA
notBefore=Dec 30 04:16:26 2026 GMT
notAfter=Jan 29 04:16:26 2027 GMT
X509v3 Subject Alternative Name: 
    DNS:localhost
X509v3 Extended Key Usage: 
    TLS Web Server Authentication
```

## The server

The JDK's `HttpsServer` with an `SSLContext` built from the server's keystore and the trust store. The identity comes from the **verified certificate**, never from a header the client could set:

```java
import com.sun.net.httpserver.*;

import javax.naming.ldap.LdapName;
import javax.net.ssl.*;
import java.io.FileInputStream;
import java.net.InetSocketAddress;
import java.security.KeyStore;
import java.security.Principal;
import java.util.Set;

public class MtlsServer {
    static final char[] PW = System.getenv("KEYSTORE_PASSWORD").toCharArray();
    static final Set<String> MAY_DELETE = Set.of("billing-service");
    static final int PORT = Integer.parseInt(System.getenv().getOrDefault("PORT", "8443"));

    public static void main(String[] args) throws Exception {
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(keyManagers("server.p12"), trustManagers("trust.p12"), null);

        HttpsServer server = HttpsServer.create(new InetSocketAddress("localhost", PORT), 0);
        server.setHttpsConfigurator(new HttpsConfigurator(ctx) {
            @Override
            public void configure(HttpsParameters params) {
                SSLParameters p = getSSLContext().getDefaultSSLParameters();
                p.setNeedClientAuth(true);                    // REQUIRE a valid client certificate
                p.setProtocols(new String[]{"TLSv1.3"});
                params.setSSLParameters(p);
            }
        });
        server.createContext("/orders", ex -> {
            String caller = commonName(((HttpsExchange) ex).getSSLSession().getPeerPrincipal());
            int status = 200;
            String body = "hello " + caller;
            if (ex.getRequestMethod().equals("DELETE") && !MAY_DELETE.contains(caller)) {
                status = 403;                                 // authenticated, but not allowed
                body = caller + " may not delete orders";
            }
            byte[] b = body.getBytes();
            ex.sendResponseHeaders(status, b.length);
            ex.getResponseBody().write(b);
            ex.close();
        });
        server.start();
        System.out.println("listening on https://localhost:" + PORT);
    }

    static String commonName(Principal p) {
        try {
            return new LdapName(p.getName()).getRdns().stream()
                    .filter(r -> r.getType().equalsIgnoreCase("CN"))
                    .map(r -> r.getValue().toString()).findFirst().orElseThrow();
        } catch (javax.naming.InvalidNameException e) {
            throw new IllegalStateException(e);
        }
    }

    static KeyManager[] keyManagers(String file) throws Exception {
        KeyStore ks = KeyStore.getInstance("PKCS12");
        try (var in = new FileInputStream(file)) { ks.load(in, PW); }
        KeyManagerFactory kmf = KeyManagerFactory.getInstance("PKIX");
        kmf.init(ks, PW);
        return kmf.getKeyManagers();
    }

    static TrustManager[] trustManagers(String file) throws Exception {
        KeyStore ts = KeyStore.getInstance("PKCS12");
        try (var in = new FileInputStream(file)) { ts.load(in, PW); }
        TrustManagerFactory tmf = TrustManagerFactory.getInstance("PKIX");
        tmf.init(ts);
        return tmf.getTrustManagers();
    }
}
```

`setNeedClientAuth(true)` *requires* a client certificate. Its sibling `setWantClientAuth(true)` only *asks*, and the handshake succeeds without one; then every handler has to cope with anonymous callers. Use `need` unless you mean `want`.

## Four callers

The client takes a keystore (or `none`), a method and a URL, and trusts only the internal CA:

```java
import javax.net.ssl.*;
import java.io.FileInputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.security.KeyStore;

public class MtlsClient {
    static final char[] PW = System.getenv("KEYSTORE_PASSWORD").toCharArray();

    // usage: java MtlsClient.java <keystore.p12 or none> <METHOD> <url>
    public static void main(String[] args) throws Exception {
        KeyManager[] km = null;
        if (!args[0].equals("none")) {
            KeyStore ks = KeyStore.getInstance("PKCS12");
            try (var in = new FileInputStream(args[0])) { ks.load(in, PW); }
            KeyManagerFactory kmf = KeyManagerFactory.getInstance("PKIX");
            kmf.init(ks, PW);
            km = kmf.getKeyManagers();
        }
        KeyStore ts = KeyStore.getInstance("PKCS12");
        try (var in = new FileInputStream("trust.p12")) { ts.load(in, PW); }
        TrustManagerFactory tmf = TrustManagerFactory.getInstance("PKIX");
        tmf.init(ts);                                  // trust the internal CA, nothing else

        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(km, tmf.getTrustManagers(), null);
        HttpClient http = HttpClient.newBuilder().sslContext(ctx).build();
        try {
            var req = HttpRequest.newBuilder(URI.create(args[2])).method(args[1], HttpRequest.BodyPublishers.noBody()).build();
            var rsp = http.send(req, HttpResponse.BodyHandlers.ofString());
            System.out.println(rsp.statusCode() + " " + rsp.body());
        } catch (Exception e) {
            System.out.println("REFUSED: " + e.getClass().getSimpleName() + ": " + e.getMessage());
        }
    }
}
```

```bash
java MtlsServer.java &
for ks in none billing.p12 intruder.p12 expired.p12; do
  printf "%-18s " $ks; java MtlsClient.java $ks GET https://localhost:8443/orders
done
```

```
none               REFUSED: IOException: HTTP/1.1 header parser received no bytes
billing.p12        200 hello billing-service
intruder.p12       REFUSED: SSLHandshakeException: (certificate_required) Received fatal alert: certificate_required
expired.p12        REFUSED: IOException: HTTP/1.1 header parser received no bytes
```

Only the caller with a valid certificate from the trusted CA got in, and the handler learned its name from the certificate.

The client's errors are vague, and they change from run to run: each refused caller shows either `header parser received no bytes` or a `Received fatal alert`. In TLS 1.3 the client finishes its side of the handshake before the server has judged the certificate, so the rejection often arrives as a closed connection, and which one the client notices first is a race. The real reasons are on the **server**. Start it with `-Djavax.net.debug=ssl:handshake` (very verbose; turn it off afterwards) and search for `Fatal`:

```
none:          Fatal (CERTIFICATE_REQUIRED): Empty client certificate chain
intruder.p12:  Fatal (CERTIFICATE_REQUIRED): Empty client certificate chain
expired.p12:   Fatal (CERTIFICATE_UNKNOWN): PKIX path validation failed: java.security.cert.CertPathValidatorException: validity check failed
```

The intruder never even sent its certificate. The server's handshake lists the CAs it accepts, and the JDK client only offers a certificate from one of them. Either way, the request never reaches application code.

`curl` and `openssl s_client` can play the client too, with the key and certificates exported to PEM:

```bash
openssl pkcs12 -in billing.p12 -nodes -passin env:KEYSTORE_PASSWORD -out billing.pem
curl --cacert ca.pem --cert billing.pem https://localhost:8443/orders     # hello billing-service
curl --cacert ca.pem https://localhost:8443/orders                         # fails: no client certificate
echo | openssl s_client -connect localhost:8443 -CAfile ca.pem -cert billing.pem -brief
```

```
CONNECTION ESTABLISHED
Protocol version: TLSv1.3
Ciphersuite: TLS_AES_256_GCM_SHA384
Peer certificate: CN=localhost
Verification: OK
```

(Output trimmed. `curl` prints `hello billing-service` for the first command; the second fails with exit code 56, a closed connection.) `billing.pem` now holds an unencrypted private key: delete it when you're done.

## Hostname verification: the other half

Call the server by IP address instead of name:

```bash
java MtlsClient.java billing.p12 GET https://127.0.0.1:8443/orders
```

```
REFUSED: SSLHandshakeException: (certificate_unknown) No subject alternative names matching IP address 127.0.0.1 found
```

The client checks that the name it dialed appears in the server certificate's SAN. That check is what stops a machine with *any* valid certificate from your CA from impersonating *this* service.

```warn header="Never turn off verification to make it work"
Every stack has a switch that disables certificate or hostname checks: `InsecureSkipVerify` in Go, `verify=False` in Python's requests, `curl -k`, a trust-all `TrustManager` in Java. Each one turns TLS into encryption with an unknown party. Fix the certificate (add the name to the SAN) instead.
```

## Authentication isn't authorization

mTLS answered *who*. Your policy still answers *what*:

```bash
java MtlsClient.java notifications.p12 DELETE https://localhost:8443/orders/42
java MtlsClient.java billing.p12 DELETE https://localhost:8443/orders/42
```

```
403 notifications may not delete orders
200 hello billing-service
```

A valid certificate from your CA proves the caller is one of your services; an allow-list per operation decides which. Without that step, any authenticated service can call everything, and one compromised service is all of them.

## Short-lived certificates

Long-lived certificates are a liability. If one leaks, it's valid for a year, and revocation (CRLs, OCSP) is unreliable in practice. The modern answer is **short-lived certificates**, hours or days, issued and renewed automatically by an internal CA or a workload identity system: SPIFFE/SPIRE, cert-manager in Kubernetes, a cloud private CA, or a service mesh. With automatic renewal, a stolen certificate is worth little, and expiry is a non-event instead of an outage.

Two habits follow even before you automate:

- **Alert on expiry**, weeks ahead. Export "days until expiry" per certificate as a metric and alert at 14 and 3 days. The certificate nobody noticed is the classic 3 a.m. outage.
- **Reload certificates without restarting.** Renewal is useless if a service only reads its certificate at startup. [Certificate rotation](info:cert-rotation) builds a server that swaps certificates live and shows a trap: already-open connections keep the old one.

A **service mesh** (Istio, Linkerd and others) puts a proxy next to each service that does mTLS, issuance, rotation and caller policy for you, so applications speak plain HTTP to their local proxy. You gain uniform identity and encryption; you pay in moving parts and harder debugging. Many teams start with TLS at the edge and mTLS on sensitive paths, and adopt a mesh when there are too many services to manage by hand.

## Summary

- A private IP address proves nothing; mTLS gives each connection a cryptographic caller identity.
- The server requires a client certificate (`setNeedClientAuth(true)`) signed by a CA it trusts for callers, and reads the identity from the verified certificate.
- Certificates need the right extensions: basic constraints for the CA, extended key usage, and names in the SAN.
- Client-side errors are vague; the server's handshake debug output has the real reason.
- Never disable certificate or hostname verification; fix the certificate.
- mTLS authenticates; you still authorize each caller per operation.
- Prefer short-lived, automatically renewed certificates, alert on expiry, and reload certificates without restarts.
