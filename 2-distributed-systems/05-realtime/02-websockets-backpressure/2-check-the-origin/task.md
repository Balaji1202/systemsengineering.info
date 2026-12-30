importance: 4

---

# Check the origin

Your WebSocket server authenticates users with a session cookie. Add an origin check to `WsServer`'s handshake: if the request has an `Origin` header that isn't `http://localhost:8000`, answer `403 Forbidden` and don't upgrade.

Test it with `curl`, sending the upgrade headers by hand. Then explain: why does the JDK's `SlowClient` still connect, and does that make the check useless?
