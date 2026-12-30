# Sessions, cookies and CSRF

Almost every web app carries its authentication state in a cookie or in a header token. The choices you make about it decide whether a stolen credential can be cut off, whether a malicious site can act as your user, and whether an XSS bug is a nuisance or a catastrophe.

## Server-side sessions or self-contained tokens

After a user logs in, whether with a password or through [OpenID Connect](info:oidc), you give them something to present on every request. There are two shapes.

A **server-side session**: the server creates a random session id, stores the session (user, expiry, permissions) in [Redis](info:redis) or a database, and sends the id in a cookie. Each request looks it up.

- Easy to revoke: delete the record and the next request is anonymous.
- Permission changes apply immediately.
- Costs a lookup per request, and shared storage.

A **self-contained token**, usually a [JWT](info:jwt-validation): the token carries the claims, and the server only verifies the signature.

- No lookup; any service with the public key can verify it.
- Hard to revoke: it stays valid until `exp`.

Neither is "more secure". Choose by what you must be able to do **during an incident**. If "log this user out everywhere, now" has to work, you need server-side state somewhere: a session store, a denylist of token ids, or very short tokens plus a refresh step the server can refuse.

## The usual hybrid

Short-lived access tokens (5 to 15 minutes) plus a **refresh token** that the server tracks. Revoking means refusing the next refresh, so the exposure after revocation is at most one access-token lifetime.

**Refresh token rotation** makes stolen refresh tokens self-defeating: every refresh returns a new refresh token and retires the old one. If a retired token is ever presented again, two parties hold copies, so the server assumes theft and **revokes the whole family** of tokens descended from that login. You'll build it in a task.

## Cookie attributes, one by one

```text
Set-Cookie: __Host-sid=voko2yYXk6J5b_7_g3I2Kz...; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=28800
```

- **`HttpOnly`**: scripts can't read it, so XSS can't steal it directly.
- **`Secure`**: sent only over HTTPS. (Browsers treat `http://localhost` as secure for development.)
- **`SameSite`**: whether the cookie goes along on cross-site requests. `Strict`: never. `Lax`: on top-level navigations (clicking a link to your site) but not on cross-site form posts, `fetch` calls or images. `None`: always, and requires `Secure`; only for genuinely cross-site uses such as embedded widgets.
- **`Path` and `Domain`**: scope. Leaving out `Domain` keeps the cookie to the exact host, not its subdomains.
- **The `__Host-` prefix**: a cookie named `__Host-...` is only accepted if it has `Secure`, `Path=/` and no `Domain`, so a compromised subdomain can't plant or overwrite it.
- **Lifetime**: a bounded `Max-Age`, plus an idle timeout and an absolute maximum enforced on the server.

## CSRF: when the browser helps the attacker

**Cross-site request forgery**: you're logged in to `bank.example`. You visit `evil.example`, which contains a hidden form that posts to `bank.example/transfer`. The browser **attaches your cookie automatically**, so the bank sees an authenticated request. The attacker never sees the cookie, but the transfer happens.

Defenses, in layers:

1. **`SameSite=Lax` or `Strict`** on the session cookie: the browser doesn't send it on a cross-site POST. This is the modern first line. Chromium-based browsers treat a cookie without `SameSite` as `Lax`, but not every browser does, so always set it explicitly.
2. **Fetch metadata and `Origin`**: browsers send `Sec-Fetch-Site` (`same-origin`, `same-site`, `cross-site`, `none`) and an `Origin` header on state-changing requests. Refuse cross-site ones.
3. **A CSRF token**: a random value tied to the session, sent in a header or form field. The attacker's page can't read it, because the same-origin policy stops it reading your responses.
4. **Never change state on `GET`.** Links and images make cross-site GETs trivially.

APIs that authenticate with an `Authorization: Bearer` header that JavaScript attaches aren't exposed to classic CSRF, because the browser never adds that header by itself, and a cross-site page that tries gets stopped by a CORS preflight (see [CORS](https://balaji1202.github.io/java.info/cors.html)). The price is that the token lives where scripts can reach it: the trade-off from [the OAuth article](info:oauth-pkce).

## A session server with CSRF defenses

Here's a complete server on the JDK's `HttpServer`: login with a new session id and a per-session CSRF token, a state-changing `POST /transfer` with two CSRF layers, idle and absolute timeouts, and a logout that really ends the session.

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.time.Duration;
import java.time.Instant;
import java.util.Base64;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

public class SessionServer {
    record Session(String user, String csrf, Instant created, Instant lastSeen) {}

    static final int PORT = Integer.parseInt(System.getenv().getOrDefault("PORT", "8080"));
    static final String ORIGIN = "http://localhost:" + PORT;
    static final Duration IDLE = Duration.ofMinutes(30), ABSOLUTE = Duration.ofHours(8);
    static final Map<String, Session> sessions = new ConcurrentHashMap<>();   // Redis in production
    static final SecureRandom RANDOM = new SecureRandom();

    public static void main(String[] args) throws IOException {
        HttpServer s = HttpServer.create(new InetSocketAddress("localhost", PORT), 0);
        s.createContext("/login", SessionServer::login);
        s.createContext("/transfer", SessionServer::transfer);
        s.createContext("/logout", SessionServer::logout);
        s.start();
        System.out.println("listening on " + ORIGIN);
    }

    static void login(HttpExchange ex) throws IOException {
        // (password check omitted: see the authentication article)
        String user = "alice";
        String id = random();                       // a NEW id at every login: no session fixation
        sessions.put(id, new Session(user, random(), Instant.now(), Instant.now()));
        ex.getResponseHeaders().add("Set-Cookie",
                "__Host-sid=" + id + "; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=28800");
        send(ex, 200, "csrf=" + sessions.get(id).csrf());
    }

    static void transfer(HttpExchange ex) throws IOException {
        Session s = current(ex);
        if (s == null) { send(ex, 401, "log in first"); return; }
        if (!ex.getRequestMethod().equals("POST")) { send(ex, 405, "POST only"); return; }

        // layer 1: browsers say where a request came from
        String site = ex.getRequestHeaders().getFirst("Sec-Fetch-Site");
        String origin = ex.getRequestHeaders().getFirst("Origin");
        if ("cross-site".equals(site) || (origin != null && !origin.equals(ORIGIN))) {
            send(ex, 403, "cross-site request refused"); return;
        }
        // layer 2: a token the attacker's page cannot read
        String token = ex.getRequestHeaders().getFirst("X-CSRF-Token");
        if (token == null || !MessageDigest.isEqual(token.getBytes(), s.csrf().getBytes())) {
            send(ex, 403, "missing or wrong CSRF token"); return;
        }
        send(ex, 200, "transferred 100 for " + s.user());
    }

    static void logout(HttpExchange ex) throws IOException {
        String id = cookie(ex);
        if (id != null) sessions.remove(id);        // the server forgets it: a stolen copy is now useless
        ex.getResponseHeaders().add("Set-Cookie", "__Host-sid=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0");
        send(ex, 200, "bye");
    }

    static Session current(HttpExchange ex) {
        String id = cookie(ex);
        Session s = id == null ? null : sessions.get(id);
        if (s == null) return null;
        Instant now = Instant.now();
        if (now.isAfter(s.lastSeen().plus(IDLE)) || now.isAfter(s.created().plus(ABSOLUTE))) {
            sessions.remove(id);
            return null;
        }
        Session touched = new Session(s.user(), s.csrf(), s.created(), now);   // sliding idle timeout
        sessions.put(id, touched);
        return touched;
    }

    static String cookie(HttpExchange ex) {
        String header = ex.getRequestHeaders().getFirst("Cookie");
        if (header == null) return null;
        for (String part : header.split(";")) {
            String[] kv = part.trim().split("=", 2);
            if (kv[0].equals("__Host-sid") && kv.length == 2) return kv[1];
        }
        return null;
    }

    static String random() {
        byte[] b = new byte[32];
        RANDOM.nextBytes(b);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(b);
    }

    static void send(HttpExchange ex, int status, String body) throws IOException {
        byte[] b = body.getBytes(StandardCharsets.UTF_8);
        ex.sendResponseHeaders(status, b.length);
        ex.getResponseBody().write(b);
        ex.close();
    }
}
```

Run it with `java SessionServer.java` (set `PORT` if 8080 is taken, and use that port below) and play the attacker with `curl` in a second terminal. Log in; `-D` saves the response headers to a file, so you can see the cookie:

```bash
curl -s -D headers.txt -X POST localhost:8080/login; echo; cat headers.txt
```

```
csrf=QmUtgviwUfyD89-NYKHOlnFG-OeuRTfAKJ3v_WIw9IY
HTTP/1.1 200 OK
Date: Wed, 30 Dec 2026 09:13:34 GMT
Content-length: 48
Set-cookie: __Host-sid=nWDysRYFVTf54vtpnIIN5_vPCMblUFlDB2vc5mGGOKE; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=28800
```

Copy the two values into shell variables, and make `curl` print each status code after the body:

```bash
SID=nWDysRYFVTf54vtpnIIN5_vPCMblUFlDB2vc5mGGOKE      # yours, from Set-cookie
CSRF=QmUtgviwUfyD89-NYKHOlnFG-OeuRTfAKJ3v_WIw9IY     # yours, from the body
alias curl="curl -s -w ' [%{http_code}]\n'"
```

Then six requests:

```bash
curl -X POST localhost:8080/transfer                                              # 1. no session
curl -X POST -H "Cookie: __Host-sid=$SID" localhost:8080/transfer                 # 2. cookie only
curl -X POST -H "Cookie: __Host-sid=$SID" -H "X-CSRF-Token: $CSRF" \
     -H "Origin: https://evil.example" -H "Sec-Fetch-Site: cross-site" localhost:8080/transfer   # 3. cross-site
curl -X POST -H "Cookie: __Host-sid=$SID" -H "X-CSRF-Token: $CSRF" \
     -H "Origin: http://localhost:8080" -H "Sec-Fetch-Site: same-origin" localhost:8080/transfer # 4. legitimate
curl -X POST -H "Cookie: __Host-sid=$SID" localhost:8080/logout                   # 5. log out
curl -X POST -H "Cookie: __Host-sid=$SID" -H "X-CSRF-Token: $CSRF" localhost:8080/transfer   # 6. old cookie
```

```
log in first [401]
missing or wrong CSRF token [403]
cross-site request refused [403]
transferred 100 for alice [200]
bye [200]
log in first [401]
```

Request 2 is what a forged form post looks like if the cookie gets through: it has the cookie but can't know the token. Request 3 is refused before the token is even checked. Request 6 is the important one for logout: the attacker kept a copy of the cookie, and it's worthless because the **server** forgot the session. Clearing the cookie in the browser alone would have left that copy valid.

`curl` lets us forge `Origin` and `Sec-Fetch-Site`, which a browser never lets a page do; that's exactly why the server can trust them from browsers. Non-browser clients can send anything, which is fine: they don't carry a victim's cookies.

## XSS changes everything

Cross-site scripting runs the attacker's JavaScript **in your origin**. It can read anything not `HttpOnly`, read your CSRF token from the page, and send authenticated requests as the user. `HttpOnly` stops the cookie from being stolen, but not from being *used* while the page is open. So XSS has to be prevented, not just contained: frameworks that escape by default, no `innerHTML` or `dangerouslySetInnerHTML` with untrusted data, a strict Content Security Policy, sanitizing any HTML you must render, and Trusted Types.

## Logout, expiry and "log out everywhere"

- **Logout** deletes the server-side session (or denylists the token) *and* clears the cookie.
- **Idle and absolute timeouts**: the example expires sessions after 30 minutes idle or 8 hours total, whichever comes first.
- **Password or permission changes** invalidate the user's other sessions and refresh tokens.
- **Re-authentication** for sensitive actions (changing email, adding a payment method): require a recent login, using `auth_time` from OIDC, or a step-up with MFA.
- **Session fixation**: issue a **new** session id at login, as `login` does, so an id the attacker planted before login is useless after it.
- **Active sessions**: list a user's sessions and offer "sign out other devices". "Remember me" is a long-lived credential: store a hashed value server-side, rotate it on use, and make it revocable.

```warn header="Tokens in URLs leak"
Never put session ids or tokens in query strings. URLs end up in server logs, browser history, analytics, and the `Referer` header sent to other sites.
```

## Summary

- Server-side sessions are easy to revoke; self-contained tokens are easy to verify. Choose by what you must do in an incident.
- Short access tokens plus tracked refresh tokens with rotation and reuse detection are the common hybrid.
- Session cookies: `HttpOnly`, `Secure`, `SameSite=Lax` or `Strict`, the `__Host-` prefix, and bounded lifetimes.
- CSRF works because browsers attach cookies automatically. Layer `SameSite`, `Sec-Fetch-Site`/`Origin` checks and a CSRF token, and never change state on `GET`.
- `HttpOnly` doesn't make XSS harmless; prevent XSS.
- Logout must end the session on the server. Rotate the session id at login, and expire sessions on idle and absolute timeouts.
