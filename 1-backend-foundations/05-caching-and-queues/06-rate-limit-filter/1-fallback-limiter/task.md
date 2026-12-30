importance: 4

---

# A fallback limiter

Failing open leaves the API unprotected while Redis is down; failing closed takes the API down with Redis. Give `RateLimitedServer` a third policy: when Redis fails, fall back to a token bucket kept in the server's own memory, per key.

The service runs as several instances behind a load balancer, and each instance's fallback only sees its own share of the traffic. Read the number of instances from an `INSTANCES` environment variable and size the local buckets so the total across instances stays close to the shared limit (capacity 20, 10 per second).

Test it against a port where nothing listens, as in the article, with `INSTANCES=2`, using the same client.
