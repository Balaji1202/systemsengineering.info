# OAuth 2 and PKCE

You've clicked "Sign in with Google" and "Allow this app to see your calendar". Behind both is **OAuth 2.0**, a protocol that lets one application act on a user's behalf at another service **without ever seeing the user's password**. The protocol has many flows, which is a common source of confusion.

Only a few matter today, and the rules for browser apps have changed over the years. This article explains the one flow you should use, **authorization code with PKCE**, builds it by hand in Java against a real identity provider, and then attacks it.

## The four roles

- **Resource owner**: the user.
- **Client**: the application that wants access. Your SPA, your mobile app, or a backend.
- **Authorization server**: authenticates the user, asks for consent, and issues tokens. Keycloak, Auth0, Okta, Entra ID, Google, or your company's identity provider.
- **Resource server**: the API that accepts the tokens.

OAuth is about **delegated authorization**: "this client may do these things on my behalf". It deliberately says nothing about *who* the user is. That's the job of [OpenID Connect](info:oidc), the layer on top, in the next article.

Three kinds of thing come out of it:

- An **access token**: the credential the client sends to the API. Short-lived, usually minutes. It may be an opaque string or a JWT.
- A **refresh token**: a longer-lived credential used only to get new access tokens from the authorization server. It needs more protection than the access token.
- **Scopes**: the permissions granted, such as `orders:read`. Ask for the fewest you need; the API must check them.

## Authorization code with PKCE

![The authorization code flow with PKCE](oauth-pkce-flow.svg)

1. The client generates a random secret, the **code verifier**, and its SHA-256 hash, the **code challenge**. It also generates a random `state`.
2. It redirects the browser to the authorization server's `/authorize` endpoint with its `client_id`, `redirect_uri`, `scope`, `state` and the challenge.
3. The user logs in and consents. The authorization server redirects back to `redirect_uri` with a short-lived, single-use **authorization code** and the same `state`.
4. The client checks that `state` matches what it sent.
5. The client sends the code **and the original verifier** to the `/token` endpoint.
6. The server hashes the verifier, compares it with the challenge from step 2, and only then returns the tokens.

**PKCE** (Proof Key for Code Exchange, said "pixy", RFC 7636) exists because the code travels through the browser in a redirect URL. There it can be intercepted: by a malicious app registered for the same URL scheme on a phone, a browser extension, or a log that records URLs. Without PKCE, whoever holds the code can redeem it. With PKCE, the code is useless without the verifier, which never left the client. The challenge was public, but a hash can't be reversed into the verifier.

Generating the pair takes a few lines of JDK code. RFC 7636 includes a test vector, so you can check your implementation against it:

```java
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Base64;

public class Pkce {
    static final Base64.Encoder B64URL = Base64.getUrlEncoder().withoutPadding();

    static String newVerifier() {
        byte[] bytes = new byte[32];                    // 32 random bytes -> 43 characters
        new SecureRandom().nextBytes(bytes);
        return B64URL.encodeToString(bytes);
    }

    static String challenge(String verifier) throws Exception {
        byte[] hash = MessageDigest.getInstance("SHA-256")
                .digest(verifier.getBytes(StandardCharsets.US_ASCII));
        return B64URL.encodeToString(hash);
    }

    public static void main(String[] args) throws Exception {
        // the test vector from RFC 7636, Appendix B
        String v = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
        String expected = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM";
        System.out.println("RFC vector matches: " + challenge(v).equals(expected));

        String verifier = newVerifier();
        System.out.println("verifier:  " + verifier + " (" + verifier.length() + " chars)");
        System.out.println("challenge: " + challenge(verifier));
    }
}
```

```
RFC vector matches: true
verifier:  AVysZ0WIt75Cet7W-l3JN7MqHEDrmTozQNRu37cQeS8 (43 chars)
challenge: 94CPST65NsvBgDwiRgQ7YBAH-kbBtkYKxBOUBM2LJV8
```

Your verifier will differ every run; that's the point. Note **base64url without padding**: plain base64 (`+`, `/`, `=`) is a classic reason a hand-written PKCE client gets `invalid_grant`.

Two other parameters carry their own weight:

- **`state`** ties the response to the request. Without it, an attacker can feed *their* authorization code into *your* callback and log you into their account (a login CSRF). Generate it randomly, store it, compare it on return.
- **`redirect_uri`** must match a pre-registered value **exactly**. Wildcards and loose prefix matching let an attacker steer the code to a URL they control, which is one of the most exploited OAuth mistakes.

## Which flows, today

The IETF's OAuth security best current practice, **RFC 9700** (January 2025), is the reference. In short:

- **Authorization code with PKCE** for every client that has a user: SPAs, mobile apps, and server-side web apps. PKCE is required for public clients and recommended for confidential ones too.
- **Implicit flow** (tokens returned directly in the URL fragment): don't use it. Tokens end up in browser history and logs, and nothing binds them to the client. It was the SPA flow of the 2010s; PKCE replaced it.
- **Resource owner password credentials** (the app collects the user's password and sends it): must not be used. It defeats the point of OAuth.
- **Client credentials**: for service-to-service calls with no user. The client authenticates as itself (a secret or, better, a certificate or signed assertion) and gets a token for its own permissions. Use it for batch jobs and backend integrations.
- **Device authorization**: for devices without a good browser, such as TVs and CLIs. It's the "go to this URL and enter this code" screen.

The OAuth 2.1 work in the IETF consolidates these rules into one document: PKCE for all, no implicit grant, no password grant, exact redirect URI matching.

```warn header="A public client has no secret"
An SPA or mobile app is a **public client**: anything shipped to the user's device can be extracted, so it can't keep a client secret. Don't embed one "to be safe"; it isn't. That's exactly the gap PKCE fills.
```

## Where a browser app keeps tokens

Where a single-page app should keep its tokens is a long-running argument, and there's no free option:

- **`localStorage` or `sessionStorage`**: readable by any script on the page, so one XSS bug steals the tokens.
- **Memory only**: safer against casual theft and lost on reload; still reachable by XSS while the page runs.
- **`HttpOnly` cookies**: scripts can't read them, so XSS can't exfiltrate them, although it can still act as the user while the page is open. Cookies need CSRF defenses; see [sessions, cookies and CSRF](info:sessions-csrf).
- **Backend for frontend (BFF)**: the browser never sees an OAuth token. A small backend you control runs the flow, keeps the tokens server-side, and gives the browser an ordinary session cookie. It calls APIs with the access token on the browser's behalf.

The IETF's guidance for browser-based apps ranks the BFF as the most secure of these patterns, because it takes token handling away from JavaScript entirely. If you do keep tokens in the browser, keep access tokens short-lived, use refresh token rotation, and invest in XSS defenses such as a strict Content Security Policy.

Short access tokens (5 to 15 minutes) limit what a stolen one is worth. Refresh tokens extend the session and are where revocation happens; [sessions](info:sessions-csrf) covers rotation and reuse detection.

## Walkthrough: PKCE by hand against Keycloak

Login libraries hide every parameter. Doing the flow once without one means you can debug it when a library fails. We'll run **Keycloak**, an open-source identity provider, locally. First pick two throwaway passwords, one for Keycloak's admin and one for the test user, and export them, so they stay out of your shell history and out of the commands below:

```bash
read -rs KC_ADMIN_PASSWORD && export KC_ADMIN_PASSWORD     # type a password, then Enter
read -rs ALICE_PASSWORD && export ALICE_PASSWORD
```

Then start Keycloak:

```bash
docker run -d --name kc -p 127.0.0.1:8180:8080 \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD="$KC_ADMIN_PASSWORD" \
  quay.io/keycloak/keycloak:26.8 start-dev
```

Keycloak takes about half a minute to start; `docker logs kc` shows `Listening on: http://0.0.0.0:8080` when it's ready. `start-dev` is Keycloak's development mode: HTTP, an embedded database, relaxed settings. Never run it in production. Configure it with its admin CLI, `kcadm.sh`, inside the container. A realm `lab`, a **public** client `spa` that requires PKCE with `S256` and accepts exactly one redirect URI, an optional scope `orders:read` whose tokens name the API `orders-api` as their audience (an **audience mapper**; [the next article](info:oidc) explains audiences), and a test user:

```bash
kc() { docker exec kc /opt/keycloak/bin/kcadm.sh "$@"; }
kc config credentials --server http://localhost:8080 --realm master --user admin --password "$KC_ADMIN_PASSWORD"
kc create realms -s realm=lab -s enabled=true
kc create clients -r lab -s clientId=spa -s publicClient=true -s standardFlowEnabled=true \
   -s directAccessGrantsEnabled=false \
   -s 'redirectUris=["http://localhost:3000/callback"]' -s 'webOrigins=["http://localhost:3000"]' \
   -s 'attributes={"pkce.code.challenge.method":"S256"}' -i      # prints the client's id
kc create client-scopes -r lab -s name=orders:read -s protocol=openid-connect -i   # prints the scope's id
kc update clients/<client id>/optional-client-scopes/<scope id> -r lab   # paste the two ids
kc create client-scopes/<scope id>/protocol-mappers/models -r lab -s name=orders-api-audience \
   -s protocol=openid-connect -s protocolMapper=oidc-audience-mapper \
   -s 'config={"included.custom.audience":"orders-api","access.token.claim":"true","id.token.claim":"false"}'
kc create users -r lab -s username=alice -s enabled=true -s email=alice@example.com \
   -s emailVerified=true -s firstName=Alice -s lastName=Doe
kc set-password -r lab --username alice --new-password "$ALICE_PASSWORD"
```

Every provider publishes its endpoints in a **discovery document**:

```bash
curl -s http://localhost:8180/realms/lab/.well-known/openid-configuration
```

The fields we need:

```
issuer = http://localhost:8180/realms/lab
authorization_endpoint = http://localhost:8180/realms/lab/protocol/openid-connect/auth
token_endpoint = http://localhost:8180/realms/lab/protocol/openid-connect/token
jwks_uri = http://localhost:8180/realms/lab/protocol/openid-connect/certs
code_challenge_methods_supported = ['plain', 'S256']
```

Now the client. It prints the authorization URL, listens on `localhost:3000` for the redirect, checks `state`, and redeems the code with the verifier:

```java
import com.sun.net.httpserver.HttpServer;

import java.net.InetSocketAddress;
import java.net.URI;
import java.net.URLDecoder;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.CountDownLatch;

public class PkceLogin {
    static final String ISSUER = System.getenv().getOrDefault("ISSUER", "http://localhost:8180/realms/lab");
    static final String CLIENT_ID = "spa";
    static final String REDIRECT = "http://localhost:3000/callback";
    static final Base64.Encoder B64URL = Base64.getUrlEncoder().withoutPadding();

    public static void main(String[] args) throws Exception {
        String verifier = random(32);
        String state = random(16);
        String nonce = random(16);
        String challenge = B64URL.encodeToString(MessageDigest.getInstance("SHA-256")
                .digest(verifier.getBytes(StandardCharsets.US_ASCII)));

        // 1. the front channel: send the user's browser to the authorization server
        String authorize = ISSUER + "/protocol/openid-connect/auth?" + form(Map.of(
                "response_type", "code",
                "client_id", CLIENT_ID,
                "redirect_uri", REDIRECT,
                "scope", "openid orders:read",
                "state", state,
                "nonce", nonce,
                "code_challenge", challenge,
                "code_challenge_method", "S256"));
        System.out.println("Open this URL in a browser:\n" + authorize + "\n");

        // 2. the redirect comes back to us with a code
        var done = new CountDownLatch(1);
        HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 3000), 0);
        server.createContext("/callback", ex -> {
            Map<String, String> q = query(ex.getRequestURI().getRawQuery());
            String reply;
            if (!state.equals(q.get("state"))) {
                reply = "state mismatch: refusing to continue";          // CSRF on the redirect
            } else {
                try {
                    reply = redeem(q.get("code"), verifier);
                } catch (Exception e) {
                    reply = "token request failed: " + e;
                }
            }
            System.out.println(reply);
            byte[] body = "Done. Check the terminal.".getBytes();
            ex.sendResponseHeaders(200, body.length);
            ex.getResponseBody().write(body);
            ex.close();
            done.countDown();
        });
        server.start();
        done.await();
        server.stop(0);
    }

    // 3. the back channel: exchange the code and the ORIGINAL verifier for tokens
    static String redeem(String code, String verifier) throws Exception {
        var request = HttpRequest.newBuilder(URI.create(ISSUER + "/protocol/openid-connect/token"))
                .header("Content-Type", "application/x-www-form-urlencoded")
                .POST(HttpRequest.BodyPublishers.ofString(form(Map.of(
                        "grant_type", "authorization_code",
                        "code", code,
                        "redirect_uri", REDIRECT,
                        "client_id", CLIENT_ID,
                        "code_verifier", verifier))))
                .build();
        var response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
        return response.statusCode() + " " + response.body();
    }

    static String random(int bytes) {
        byte[] b = new byte[bytes];
        new SecureRandom().nextBytes(b);
        return B64URL.encodeToString(b);
    }

    static String form(Map<String, String> params) {
        var sb = new StringBuilder();
        params.forEach((k, v) -> sb.append(sb.isEmpty() ? "" : "&")
                .append(k).append('=').append(URLEncoder.encode(v, StandardCharsets.UTF_8)));
        return sb.toString();
    }

    static Map<String, String> query(String raw) {
        var m = new HashMap<String, String>();
        if (raw == null) return m;
        for (String pair : raw.split("&")) {
            String[] kv = pair.split("=", 2);
            m.put(kv[0], kv.length > 1 ? URLDecoder.decode(kv[1], StandardCharsets.UTF_8) : "");
        }
        return m;
    }
}
```

If you published Keycloak on a port other than 8180, set `ISSUER` to match, for example `export ISSUER=http://localhost:8181/realms/lab`. Run `java PkceLogin.java`, open the printed URL, and log in as `alice` with `$ALICE_PASSWORD`. The browser lands on `/callback`, and the terminal shows the token response (shortened here):

```
200 {"access_token":"eyJhbGciOiJSUzI1NiIs...","expires_in":300,"refresh_expires_in":1800,
"refresh_token":"eyJhbGciOiJIUzUxMiIs...","token_type":"Bearer","id_token":"eyJhbGciOiJSUzI1NiIs...",
"scope":"openid profile email orders:read", ...}
```

An access token valid for 300 seconds, a refresh token, and, because we asked for the `openid` scope, an ID token. The [next article](info:oidc) opens them up.

Each token is three base64url parts separated by dots, and the middle one is JSON. This shell function prints it. Base64url writes `-` and `_` where plain base64 writes `+` and `/`, and drops the `=` padding, so the function puts both back before decoding:

```bash
jwt_payload() {
  local p=$(echo "$1" | cut -d. -f2 | tr '_-' '/+')
  while [ $(( ${#p} % 4 )) -ne 0 ]; do p="$p="; done
  echo "$p" | base64 -d; echo
}
```

Copy the `access_token` value from the output and run `jwt_payload 'eyJhbGciOiJSUzI1NiIs...'` to see claims such as `"preferred_username":"alice"` and `"scope":"openid profile email orders:read"`. Decoding needs no key: anyone holding a token can read it.

```smart header="Where the nonce came from"
`nonce` isn't part of OAuth itself; it's an OpenID Connect parameter, echoed back inside the ID token. We send it now so the next article can check it.
```

## Attacking the flow

The flow only protects you if the server enforces each rule. Test them. To redeem a code by hand, use the RFC test pair from earlier as your verifier and challenge, and open this URL in the browser:

```text
http://localhost:8180/realms/lab/protocol/openid-connect/auth?response_type=code&client_id=spa&redirect_uri=http://localhost:3000/callback&scope=openid&state=s1&code_challenge=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM&code_challenge_method=S256
```

After you log in, the browser goes to `localhost:3000/callback`. Nothing is listening there now, so the page fails to load, but the address bar shows `...&code=...`. Copy the code into a variable (`CODE=...`) and redeem it with `curl` within a minute, before it expires:

```bash
curl -s http://localhost:8180/realms/lab/protocol/openid-connect/token \
  -d grant_type=authorization_code -d client_id=spa \
  -d redirect_uri=http://localhost:3000/callback \
  -d code="$CODE" -d code_verifier=dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
```

Change the verifier, send the same code twice, or edit the URL's parameters. These are the responses Keycloak 26.8 gave:

| Experiment | Result |
|---|---|
| Change one character of the verifier | `400 {"error":"invalid_grant","error_description":"PKCE verification failed: Code mismatch"}` |
| Then retry with the right verifier | `400 {"error":"invalid_grant","error_description":"Code not valid"}`: the failed attempt burned the code |
| Redeem a code a second time | `400 {"error":"invalid_grant","error_description":"Code not valid"}` |
| `redirect_uri=http://localhost:3000/evil` | `400` page: `Invalid parameter: redirect_uri`. No redirect happens at all |
| Leave out `code_challenge` | Redirect back with `error=invalid_request&error_description=Missing+parameter: code_challenge_method` |
| `response_type=token` (implicit) | Redirect back with `error=unauthorized_client` and "Implicit flow is disabled for the client" |

Each row is a rule from earlier: the verifier proves the redeemer started the flow, codes are single-use, redirect URIs match exactly, PKCE is mandatory, and the implicit flow is off.

Clean up with `docker rm -f kc` when you're done with this and the next article.

## Summary

- OAuth 2 delegates authorization: a client gets tokens to call an API on a user's behalf without the user's password. Identity is OpenID Connect's job.
- Use **authorization code with PKCE** for every client with a user. The verifier proves that whoever redeems the code started the flow; the code alone is useless.
- Check `state` on return, and register exact `redirect_uri` values.
- Don't use the implicit or password grants; use client credentials for service-to-service calls. RFC 9700 is the current security reference.
- Public clients (SPAs, mobile apps) can't keep secrets. A BFF keeps tokens out of the browser entirely.
- Test the rules: wrong verifier, replayed code, wrong redirect URI, missing PKCE. The authorization server must refuse each.
