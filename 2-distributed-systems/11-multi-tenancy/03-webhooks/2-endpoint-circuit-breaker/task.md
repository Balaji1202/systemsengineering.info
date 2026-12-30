importance: 4

---

# A circuit breaker per endpoint

Your delivery workers send webhooks for all tenants. One customer's endpoint has started timing out on every request, and each timeout holds a worker for 10 seconds.

Write an `EndpointBreaker` class, one instance per endpoint:

- `allow(now)` says whether a delivery may be attempted now.
- `record(success, now)` records an attempt's outcome.
- After 5 consecutive failures, the breaker opens: no calls for 10 minutes. After that, one call probes; if it fails, the breaker opens again at once; if it succeeds, the endpoint is back to normal.

Simulate six failing calls and show what happens, then what happens after 10 minutes. What should happen to deliveries that arrive for the endpoint while the breaker is open?
