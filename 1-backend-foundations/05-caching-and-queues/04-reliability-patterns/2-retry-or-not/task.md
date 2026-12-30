importance: 4

---

# Retry or not?

A service calls other services over HTTP. For each outcome, say whether it should retry, and how:

1. `GET /products/42` timed out after 2 seconds.
2. `POST /payments` returned `503 Service Unavailable`. The request carries an `Idempotency-Key` header.
3. `POST /payments` timed out. The request has no idempotency key.
4. `POST /orders` returned `422 Unprocessable Content`.
5. `GET /search?q=lamp` returned `429 Too Many Requests` with `Retry-After: 30`.
6. `GET /users/7` returned `404 Not Found`.
