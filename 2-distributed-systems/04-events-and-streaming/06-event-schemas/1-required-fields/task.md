importance: 4

---

# No silent zeros

In the article, the tolerant reader turned a missing `totalCents` into `0`. Change the consumer's record so that:

- unknown fields are still ignored,
- an optional `couponCode` may be absent (and is then `null`),
- a missing `eventId`, `orderId` or `totalCents` makes deserialization fail with a message naming the field.

Show it rejecting the old event and accepting a complete one. What should the consumer then do with the rejected event?
