importance: 4

---

# Which parts are exactly-once?

A service reads `orders.placed`, looks up the customer's loyalty tier in Postgres, writes `orders.enriched` to Kafka, and sends a "thanks for your order" email. It uses a transactional producer, `sendOffsetsToTransaction`, and `read_committed` consumers.

For each of the following, say whether it happens exactly once, at least once or at most once, and why:

1. A record appearing in `orders.enriched`, as seen by a `read_committed` consumer.
2. The Postgres lookup.
3. The email.
4. A record appearing in `orders.enriched`, as seen by a consumer with default settings.

Then say what the email needs.
