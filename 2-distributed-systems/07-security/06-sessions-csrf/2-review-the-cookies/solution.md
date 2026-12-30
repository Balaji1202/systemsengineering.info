1. **`session`**: no `HttpOnly` (XSS can read it), no `Secure` (it can travel over plain HTTP), no `SameSite` (behavior depends on the browser), `Domain=example.com` sends it to every subdomain, including any marketing site or user-content host you run, and it lives for a year. Instead:

   ```text
   Set-Cookie: __Host-session=4f9a...; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=28800
   ```

   plus idle and absolute timeouts on the server.

2. **`auth_token`**: a JWT in a cookie without `HttpOnly`, so scripts can read it, and `SameSite=None`, so the browser sends it on every cross-site request: CSRF is wide open unless every endpoint checks a token. Unless the app really is embedded cross-site, use `HttpOnly; Secure; SameSite=Lax; Path=/` and the `__Host-` prefix. Also ask whether a long-lived JWT is the right thing to keep in the browser at all.

3. **`csrf`**: this one is fine *if* the server renders the token into the page (a hidden form field or a meta tag) and compares it with the cookie (the "double-submit" pattern). If the page's JavaScript is supposed to read the cookie and copy it into a header, `HttpOnly` makes that impossible, and every request will fail the check. A CSRF token isn't a credential by itself, so it doesn't need `HttpOnly`; it does need to be unpredictable and tied to the session.
