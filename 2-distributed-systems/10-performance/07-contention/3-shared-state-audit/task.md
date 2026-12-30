importance: 3

---

# Audit the shared state on a request path

A Spring Boot order service does the following on every request. For each item, say whether it's shared mutable state, whether it could become contended at a few thousand requests per second on 16 cores, and what you'd use.

1. Increments a `requestsServed` counter for a dashboard.
2. Reads feature flags that an admin endpoint changes a few times a day.
3. Assigns each order a unique, increasing order number.
4. Looks up product details in an in-process map that's filled on demand from the database.
5. Writes a log line through the logging framework.
6. Updates a `lastSeen` timestamp per customer in a `HashMap<Long, Instant>`.
7. Increments the stock count of the product being ordered, in the database.
