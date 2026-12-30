Each layer multiplies the attempts of the layer above it:

- the app makes 3 attempts,
- each reaches the gateway, which makes 3 attempts: 9 calls to the profile service,
- each makes 3 attempts through the driver: **27 calls to the database** for one tap.

With a thousand users tapping "Save" (and tapping again when it doesn't work), the database is hit with tens of thousands of calls at exactly the moment it's trying to recover. The retries turn an outage into a longer one.

Retry at **one** layer, usually the outermost one that knows whether the operation is safe to repeat and how long the user will wait: here, the app (with an idempotency key) or the gateway. Inner layers should fail fast and pass the error up, perhaps with one quick retry for errors that are known to be transient, such as a dropped pooled connection. Add a circuit breaker in the profile service, so that once the database is known to be down, calls fail immediately instead of waiting for timeouts, and pass the remaining deadline down so no layer keeps retrying after the user has given up.
