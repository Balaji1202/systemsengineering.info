# Validating JWTs

A JWT's claims are readable by anyone: decode the middle part and you see the user's name, roles, and expiry. Reading them to show a name on screen is fine. But **decoding is not validating**: anyone can write a token with any claims in it. A backend that decides access from a token must **verify** it: the signature, who issued it, who it's for, and when it's valid. Mistakes here have caused real breaches, and the failure is silent. A forged token doesn't throw an error; it just works.

Here you forge tokens, watch a naive validator accept them, and then configure a library so it refuses every one. The issuer is the authorization server from [OAuth 2 and PKCE](info:oauth-pkce); the API validating its tokens is yours.

## What a JWT is

A JWT (JSON Web Token) is three base64url parts separated by dots:

```text
eyJhbGciOiJSUzI1NiIsImtpZCI6ImsxIn0 . eyJpc3MiOiJodHRwczovL2lkcC5leGFtcGxlIiwic3ViIjoidXNlci00MiJ9 . kQ3x...
   header {"alg":"RS256","kid":"k1"}      payload (the claims)                                          signature
```

The **header** names the signing algorithm (`alg`) and usually the key id (`kid`). The **payload** holds the claims: `iss`, `sub`, `aud`, `exp` and friends, which [OpenID Connect](info:oidc) introduced. The **signature** covers the first two parts.

Anyone can read the header and payload; only the signature proves that the holder of the issuer's private key wrote them and that nobody changed them since. A signed JWT is **not encrypted**, so never put secrets or sensitive personal data in its claims.

## Forging tokens

Let's be the attacker first. These helpers mint tokens the way an issuer does, and the way an attacker does: RS256 with a private key, HS256 with any bytes we like as the HMAC secret, and `alg: none` with no signature at all. They use Jackson for JSON (`jackson-databind` 2.23.1) and only the JDK for cryptography. Everything in this section and the next three goes in one file, `JwtLab.java`, which starts like this:

```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import com.nimbusds.jose.proc.JWSVerificationKeySelector;
import com.nimbusds.jose.proc.SecurityContext;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.proc.DefaultJWTClaimsVerifier;
import com.nimbusds.jwt.proc.DefaultJWTProcessor;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.interfaces.RSAPublicKey;
import java.util.*;

public class JwtLab {
    static final ObjectMapper JSON = new ObjectMapper();
    static final Base64.Encoder B64 = Base64.getUrlEncoder().withoutPadding();
    static final Base64.Decoder D64 = Base64.getUrlDecoder();
    static final String ISS = "https://idp.example";
    static final String AUD = "orders-api";
    // ... the methods below go here
}
```

The minting helpers:

```java
    static String b64json(Map<String, Object> m) throws Exception {
        return B64.encodeToString(JSON.writeValueAsBytes(m));
    }

    static String rs256(PrivateKey key, String kid, Map<String, Object> claims) throws Exception {
        String input = b64json(Map.of("alg", "RS256", "typ", "JWT", "kid", kid)) + "." + b64json(claims);
        Signature s = Signature.getInstance("SHA256withRSA");
        s.initSign(key);
        s.update(input.getBytes(StandardCharsets.US_ASCII));
        return input + "." + B64.encodeToString(s.sign());
    }

    static String hs256(byte[] secret, Map<String, Object> claims) throws Exception {
        String input = b64json(Map.of("alg", "HS256", "typ", "JWT")) + "." + b64json(claims);
        return input + "." + B64.encodeToString(hmac(secret, input));
    }

    static String none(Map<String, Object> claims) throws Exception {
        return b64json(Map.of("alg", "none", "typ", "JWT")) + "." + b64json(claims) + ".";
    }

    static byte[] hmac(byte[] secret, String input) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret, "HmacSHA256"));
        return mac.doFinal(input.getBytes(StandardCharsets.US_ASCII));
    }

    static Map<String, Object> claims(String sub, String aud, long expInSeconds) {
        long now = System.currentTimeMillis() / 1000;
        var m = new LinkedHashMap<String, Object>();
        m.put("iss", ISS);
        m.put("sub", sub);
        m.put("aud", aud);
        m.put("iat", now);
        m.put("exp", now + expInSeconds);
        m.put("scope", "orders:read");
        return m;
    }
```

`claims("user-42", "orders-api", 300)` is a normal token for user 42 that expires in five minutes.

## A naive validator

Here's the kind of validator found in real code. It reads the algorithm from the header and verifies "accordingly", checks expiry, and trusts the rest:

```java
    // ---------- the naive validator: obeys the header ----------
    static String naive(String token, PublicKey trustedKey) {
        try {
            String[] p = token.split("\\.", -1);
            JsonNode header = JSON.readTree(D64.decode(p[0]));
            JsonNode body = JSON.readTree(D64.decode(p[1]));
            String input = p[0] + "." + p[1];
            byte[] sig = D64.decode(p[2]);
            boolean ok = switch (header.path("alg").asText()) {
                case "none" -> true;                                   // "unsecured JWT"
                case "HS256" -> MessageDigest.isEqual(                 // key bytes used as the HMAC secret
                        hmac(trustedKey.getEncoded(), input), sig);
                case "RS256" -> {
                    Signature s = Signature.getInstance("SHA256withRSA");
                    s.initVerify(trustedKey);
                    s.update(input.getBytes(StandardCharsets.US_ASCII));
                    yield s.verify(sig);
                }
                default -> false;
            };
            if (!ok) return "rejected (bad signature)";
            if (body.path("exp").asLong() < System.currentTimeMillis() / 1000) return "rejected (expired)";
            return "ACCEPTED as " + body.path("sub").asText();
        } catch (Exception e) {
            return "rejected (" + e.getClass().getSimpleName() + ")";
        }
    }
```

`MessageDigest.isEqual` compares in constant time. Never compare signatures or MACs with `Arrays.equals` or `String.equals`: they return as soon as a byte differs, and the timing difference can leak the right value byte by byte.

## Seven tokens

Our API trusts one issuer key. Now we mint seven tokens and run each through the naive validator, and through a library configured explicitly (next section):

```java
    public static void main(String[] args) throws Exception {
        KeyPairGenerator g = KeyPairGenerator.getInstance("RSA");
        g.initialize(2048);
        KeyPair idp = g.generateKeyPair();        // the real issuer's key
        KeyPair attacker = g.generateKeyPair();   // someone else's key

        var noExp = claims("user-42", AUD, 300);
        noExp.remove("exp");

        var tokens = new LinkedHashMap<String, String>();
        tokens.put("valid", rs256(idp.getPrivate(), "k1", claims("user-42", AUD, 300)));
        tokens.put("alg=none", none(claims("admin", AUD, 300)));
        tokens.put("HS256 signed with the public key", hs256(idp.getPublic().getEncoded(), claims("admin", AUD, 300)));
        tokens.put("aud=billing-api", rs256(idp.getPrivate(), "k1", claims("user-42", "billing-api", 300)));
        tokens.put("expired", rs256(idp.getPrivate(), "k1", claims("user-42", AUD, -600)));
        tokens.put("attacker's key", rs256(attacker.getPrivate(), "k1", claims("admin", AUD, 300)));
        tokens.put("no exp", rs256(idp.getPrivate(), "k1", noExp));

        var proc = processor((RSAPublicKey) idp.getPublic());
        System.out.printf("%-34s %-28s %s%n", "token", "naive", "nimbus, configured");
        for (var e : tokens.entrySet()) {
            System.out.printf("%-34s %-28s %s%n", e.getKey(),
                    naive(e.getValue(), idp.getPublic()), library(e.getValue(), proc));
        }
    }
```

`main` calls `processor` and `library`, which the next section shows. The whole program, with every piece in place:

```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import com.nimbusds.jose.proc.JWSVerificationKeySelector;
import com.nimbusds.jose.proc.SecurityContext;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.proc.DefaultJWTClaimsVerifier;
import com.nimbusds.jwt.proc.DefaultJWTProcessor;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.interfaces.RSAPublicKey;
import java.util.*;

public class JwtLab {
    static final ObjectMapper JSON = new ObjectMapper();
    static final Base64.Encoder B64 = Base64.getUrlEncoder().withoutPadding();
    static final Base64.Decoder D64 = Base64.getUrlDecoder();
    static final String ISS = "https://idp.example";
    static final String AUD = "orders-api";

    static String b64json(Map<String, Object> m) throws Exception {
        return B64.encodeToString(JSON.writeValueAsBytes(m));
    }

    static String rs256(PrivateKey key, String kid, Map<String, Object> claims) throws Exception {
        String input = b64json(Map.of("alg", "RS256", "typ", "JWT", "kid", kid)) + "." + b64json(claims);
        Signature s = Signature.getInstance("SHA256withRSA");
        s.initSign(key);
        s.update(input.getBytes(StandardCharsets.US_ASCII));
        return input + "." + B64.encodeToString(s.sign());
    }

    static String hs256(byte[] secret, Map<String, Object> claims) throws Exception {
        String input = b64json(Map.of("alg", "HS256", "typ", "JWT")) + "." + b64json(claims);
        return input + "." + B64.encodeToString(hmac(secret, input));
    }

    static String none(Map<String, Object> claims) throws Exception {
        return b64json(Map.of("alg", "none", "typ", "JWT")) + "." + b64json(claims) + ".";
    }

    static byte[] hmac(byte[] secret, String input) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret, "HmacSHA256"));
        return mac.doFinal(input.getBytes(StandardCharsets.US_ASCII));
    }

    static Map<String, Object> claims(String sub, String aud, long expInSeconds) {
        long now = System.currentTimeMillis() / 1000;
        var m = new LinkedHashMap<String, Object>();
        m.put("iss", ISS);
        m.put("sub", sub);
        m.put("aud", aud);
        m.put("iat", now);
        m.put("exp", now + expInSeconds);
        m.put("scope", "orders:read");
        return m;
    }

    // ---------- the naive validator: obeys the header ----------
    static String naive(String token, PublicKey trustedKey) {
        try {
            String[] p = token.split("\\.", -1);
            JsonNode header = JSON.readTree(D64.decode(p[0]));
            JsonNode body = JSON.readTree(D64.decode(p[1]));
            String input = p[0] + "." + p[1];
            byte[] sig = D64.decode(p[2]);
            boolean ok = switch (header.path("alg").asText()) {
                case "none" -> true;                                   // "unsecured JWT"
                case "HS256" -> MessageDigest.isEqual(                 // key bytes used as the HMAC secret
                        hmac(trustedKey.getEncoded(), input), sig);
                case "RS256" -> {
                    Signature s = Signature.getInstance("SHA256withRSA");
                    s.initVerify(trustedKey);
                    s.update(input.getBytes(StandardCharsets.US_ASCII));
                    yield s.verify(sig);
                }
                default -> false;
            };
            if (!ok) return "rejected (bad signature)";
            if (body.path("exp").asLong() < System.currentTimeMillis() / 1000) return "rejected (expired)";
            return "ACCEPTED as " + body.path("sub").asText();
        } catch (Exception e) {
            return "rejected (" + e.getClass().getSimpleName() + ")";
        }
    }

    // ---------- the library, configured explicitly ----------
    static DefaultJWTProcessor<SecurityContext> processor(RSAPublicKey key) {
        var jwk = new RSAKey.Builder(key).keyID("k1").build();
        var keys = new ImmutableJWKSet<SecurityContext>(new JWKSet(jwk));
        var p = new DefaultJWTProcessor<SecurityContext>();
        p.setJWSKeySelector(new JWSVerificationKeySelector<>(JWSAlgorithm.RS256, keys)); // RS256 only
        p.setJWTClaimsSetVerifier(new DefaultJWTClaimsVerifier<>(
                AUD,                                                       // aud must contain this API
                new JWTClaimsSet.Builder().issuer(ISS).build(),            // exact-match claims
                Set.of("sub", "exp", "iat")));                             // claims that must be present
        return p;
    }

    static String library(String token, DefaultJWTProcessor<SecurityContext> p) {
        try {
            JWTClaimsSet c = p.process(token, null);
            return "ACCEPTED as " + c.getSubject();
        } catch (Exception e) {
            return "rejected (" + e.getMessage() + ")";
        }
    }

    public static void main(String[] args) throws Exception {
        KeyPairGenerator g = KeyPairGenerator.getInstance("RSA");
        g.initialize(2048);
        KeyPair idp = g.generateKeyPair();        // the real issuer's key
        KeyPair attacker = g.generateKeyPair();   // someone else's key

        var noExp = claims("user-42", AUD, 300);
        noExp.remove("exp");

        var tokens = new LinkedHashMap<String, String>();
        tokens.put("valid", rs256(idp.getPrivate(), "k1", claims("user-42", AUD, 300)));
        tokens.put("alg=none", none(claims("admin", AUD, 300)));
        tokens.put("HS256 signed with the public key", hs256(idp.getPublic().getEncoded(), claims("admin", AUD, 300)));
        tokens.put("aud=billing-api", rs256(idp.getPrivate(), "k1", claims("user-42", "billing-api", 300)));
        tokens.put("expired", rs256(idp.getPrivate(), "k1", claims("user-42", AUD, -600)));
        tokens.put("attacker's key", rs256(attacker.getPrivate(), "k1", claims("admin", AUD, 300)));
        tokens.put("no exp", rs256(idp.getPrivate(), "k1", noExp));

        var proc = processor((RSAPublicKey) idp.getPublic());
        System.out.printf("%-34s %-28s %s%n", "token", "naive", "nimbus, configured");
        for (var e : tokens.entrySet()) {
            System.out.printf("%-34s %-28s %s%n", e.getKey(),
                    naive(e.getValue(), idp.getPublic()), library(e.getValue(), proc));
        }
    }
}
```

With the Jackson jars (`jackson-databind`, `jackson-core` and `jackson-annotations`, 2.23) and the Nimbus jar in `lib`, run `java -cp 'lib/*' JwtLab.java`:

```
token                              naive                        nimbus, configured
valid                              ACCEPTED as user-42          ACCEPTED as user-42
alg=none                           ACCEPTED as admin            rejected (Unsecured (plain) JWTs are rejected, extend class to handle)
HS256 signed with the public key   ACCEPTED as admin            rejected (Signed JWT rejected: Another algorithm expected, or no matching key(s) found)
aud=billing-api                    ACCEPTED as user-42          rejected (JWT aud claim rejected)
expired                            rejected (expired)           rejected (Expired JWT)
attacker's key                     rejected (bad signature)     rejected (Signed JWT rejected: Invalid signature)
no exp                             rejected (expired)           rejected (JWT missing required claims: [exp])
```

The naive validator accepted three forgeries, two of them as `admin`. Each is a well-known class of vulnerability.

**`alg: none`.** The JWT specification defines an "unsecured" token with an empty signature. A validator that obeys the header accepts anything an attacker writes by hand. Fix: never let the token choose the algorithm.

**Algorithm confusion.** The API verifies RS256 tokens with the issuer's RSA *public* key. The attacker builds an HS256 token and computes its HMAC using the public key's bytes as the secret. The naive validator sees `HS256`, hands the same key bytes to HMAC, and the MAC matches. The public key is public, so anyone can forge tokens. Fix: fix the algorithm in configuration and tie each key to one algorithm.

**A missing audience check.** The `billing-api` token was legitimately issued by the right issuer for a *different* API. Its signature is valid; it was just never meant for us. Without an audience check, every token from your identity provider works on every API. Fix: require `aud` to contain this API's identifier.

The naive validator rejected the `no exp` token only by luck: a missing claim read as `0`, which is in the past. Change one line of the expiry check and missing-`exp` tokens live forever.

## The library, configured explicitly

Don't write your own validator for production. Use a maintained library, and **configure every check yourself**. With [Nimbus JOSE + JWT](https://connect2id.com/products/nimbus-jose-jwt):

```xml
<dependency>
    <groupId>com.nimbusds</groupId>
    <artifactId>nimbus-jose-jwt</artifactId>
    <version>10.11.1</version>
</dependency>
```

```java
    // ---------- the library, configured explicitly ----------
    static DefaultJWTProcessor<SecurityContext> processor(RSAPublicKey key) {
        var jwk = new RSAKey.Builder(key).keyID("k1").build();
        var keys = new ImmutableJWKSet<SecurityContext>(new JWKSet(jwk));
        var p = new DefaultJWTProcessor<SecurityContext>();
        p.setJWSKeySelector(new JWSVerificationKeySelector<>(JWSAlgorithm.RS256, keys)); // RS256 only
        p.setJWTClaimsSetVerifier(new DefaultJWTClaimsVerifier<>(
                AUD,                                                       // aud must contain this API
                new JWTClaimsSet.Builder().issuer(ISS).build(),            // exact-match claims
                Set.of("sub", "exp", "iat")));                             // claims that must be present
        return p;
    }

    static String library(String token, DefaultJWTProcessor<SecurityContext> p) {
        try {
            JWTClaimsSet c = p.process(token, null);
            return "ACCEPTED as " + c.getSubject();
        } catch (Exception e) {
            return "rejected (" + e.getMessage() + ")";
        }
    }
```

`JWSVerificationKeySelector` binds the processor to RS256 and to keys from our own set: that one line kills both `none` and algorithm confusion. `DefaultJWTClaimsVerifier` takes the required audience, the exact-match claims (here the issuer), and the claims that must be present. It checks `exp` and `nbf` itself, with a default clock skew of 60 seconds.

```warn header="Read what your library does by default"
Run the seven tokens through a processor that has only the key selector and no `setJWTClaimsSetVerifier(...)` call. With Nimbus 10.11.1, the `aud=billing-api` token and the `no exp` token are both **accepted**: the default verifier checks the time window when `exp` is present, but neither requires `exp` nor checks issuer or audience. Libraries differ, and versions change. Test yours with forged tokens rather than trusting what you think the defaults are.
```

## The checklist

For every token your API accepts:

1. **Parse safely**; reject malformed input with `401`.
2. **Choose the algorithm and key from your own configuration.** Use `kid` only to pick among keys you already trust.
3. **Verify the signature** with a maintained library.
4. **`iss`** equals your issuer exactly.
5. **`aud`** contains this API.
6. **`exp`** is required and in the future; **`nbf`** and **`iat`** are sane. Allow a small clock skew (30 to 60 seconds).
7. **Scopes or roles** include what this endpoint needs. Missing scope on an otherwise valid token is `403`, not `401`.
8. **Token type**: an API accepts access tokens, not ID tokens. Some providers mark them (Keycloak's `typ` is `Bearer` or `ID`); the audience check usually catches it too.
9. **Revocation**, if you must cut access before expiry. [Sessions](info:sessions-csrf) covers the options.

Spring Security's resource server does most of this for you once configured; see [JWT](https://balaji1202.github.io/java.info/jwt.html) for the Spring side. The checklist is how you review that configuration.

## Keys: JWKS, caching and rotation

The issuer publishes its public keys as a **JWKS** (JSON Web Key Set) at the `jwks_uri` from its discovery document. Your API should:

- **Cache** the set, not fetch it per request.
- **Refresh** it periodically, and when a token arrives with an unknown `kid` (the issuer may have rotated), but **rate-limit** those refreshes, or an attacker sending random `kid`s makes you hammer the issuer.
- **Fail closed**: if the keys can't be fetched and the cached ones are too old, reject tokens. Never skip verification.

Nimbus's `JWKSourceBuilder` does this. Here it is against a stand-in issuer, a small HTTP server in the same program that serves one public key and counts how often its JWKS is fetched. The API validates 1,000 good tokens, then 500 tokens signed by a stranger with random `kid`s:

```java
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jose.jwk.source.JWKSource;
import com.nimbusds.jose.jwk.source.JWKSourceBuilder;
import com.nimbusds.jose.proc.JWSVerificationKeySelector;
import com.nimbusds.jose.proc.SecurityContext;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import com.nimbusds.jwt.proc.DefaultJWTProcessor;
import com.sun.net.httpserver.HttpServer;

import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Date;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicInteger;

public class JwksDemo {
    public static void main(String[] args) throws Exception {
        int port = Integer.parseInt(System.getenv().getOrDefault("JWKS_PORT", "8090"));
        RSAKey issuerKey = new RSAKeyGenerator(2048).keyID("k1").generate();
        RSAKey strangerKey = new RSAKeyGenerator(2048).generate();

        // the stand-in issuer: serves its public key and counts the fetches
        AtomicInteger fetches = new AtomicInteger();
        byte[] jwks = new JWKSet(issuerKey.toPublicJWK()).toString().getBytes(StandardCharsets.UTF_8);
        HttpServer issuer = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 0);
        issuer.createContext("/jwks.json", ex -> {
            fetches.incrementAndGet();
            ex.getResponseHeaders().set("Content-Type", "application/json");
            ex.sendResponseHeaders(200, jwks.length);
            ex.getResponseBody().write(jwks);
            ex.close();
        });
        issuer.start();

        // the API: keys come from the issuer's URL, through Nimbus's cache
        JWKSource<SecurityContext> keys = JWKSourceBuilder
                .create(URI.create("http://127.0.0.1:" + port + "/jwks.json").toURL())
                .build();
        var proc = new DefaultJWTProcessor<SecurityContext>();
        proc.setJWSKeySelector(new JWSVerificationKeySelector<>(JWSAlgorithm.RS256, keys));

        var good = new String[1000];
        for (int i = 0; i < good.length; i++) good[i] = sign(issuerKey, "k1");
        long start = System.nanoTime();
        for (String token : good) {
            proc.process(token, null);
        }
        long micros = (System.nanoTime() - start) / 1000 / 1000;
        System.out.println("1000 valid tokens: " + fetches.get() + " fetch(es), " + micros + " us per token");

        int rejected = 0;
        for (int i = 0; i < 500; i++) {
            try {
                proc.process(sign(strangerKey, UUID.randomUUID().toString()), null);
            } catch (Exception e) {
                rejected++;
            }
        }
        System.out.println("500 tokens with unknown kids: " + rejected + " rejected, fetches now " + fetches.get());
        issuer.stop(0);
    }

    static String sign(RSAKey key, String kid) throws Exception {
        var claims = new JWTClaimsSet.Builder().subject("user-42")
                .expirationTime(new Date(System.currentTimeMillis() + 300_000)).build();
        var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(kid).build(), claims);
        jwt.sign(new RSASSASigner(key));
        return jwt.serialize();
    }
}
```

Run it with `java -cp 'lib/*' JwksDemo.java` (set `JWKS_PORT` if port 8090 is taken). A typical run on a laptop:

```
1000 valid tokens: 1 fetch(es), 86 us per token
500 tokens with unknown kids: 500 rejected, fetches now 2
```

One fetch served a thousand validations, and five hundred unknown `kid`s caused only one more: the builder's default rate limit held. The per-token time is mostly the RSA signature check and includes JVM warm-up; yours will differ. You'll build the same cache by hand in a task below, which is the best way to understand what those builder options mean.

## Opaque tokens and introspection

Some providers issue **opaque** access tokens: random strings with no claims inside. The API validates them by calling the provider's **introspection** endpoint (RFC 7662), which answers "active or not, and for whom". You get immediate revocation and claims that stay private, at the cost of a network call per request (cache the answer briefly). JWTs verify locally in microseconds but stay valid until they expire. Choose by how fast you must be able to cut access off.

## Summary

- Decoding is not validating. Verify the signature, `iss`, `aud`, `exp`/`nbf`, and the scope the endpoint needs.
- Never take the algorithm or the key from the token. `alg: none`, algorithm confusion and a missing audience check each let forged or misdirected tokens through.
- Use a maintained library and configure every check explicitly; test it with forged tokens, because defaults may not check what you assume.
- Answer `401` for missing or invalid tokens, `403` for valid tokens without the needed scope.
- Cache the JWKS, refresh on unknown `kid` with a rate limit, and fail closed.
- Opaque tokens with introspection trade a network call for immediate revocation.
