importance: 3

---

# A JWKS cache that fails closed

Write `JwksCache.byKid(String kid)` that fetches a JWKS over HTTP and returns the public key for a `kid`, with:

- a TTL after which the set is refetched;
- a refetch when an unknown `kid` arrives, at most once per `minRefresh` interval;
- stale keys served while the key server is down, but only up to `maxStale`, after which every lookup fails.

Test it against a local `HttpServer` that counts fetches: 1,000 lookups of a known key; a rotation that adds a new key; 5,000 random `kid`s; and the server stopped. You may use Nimbus's `JWKSet.parse` to read the JSON.
