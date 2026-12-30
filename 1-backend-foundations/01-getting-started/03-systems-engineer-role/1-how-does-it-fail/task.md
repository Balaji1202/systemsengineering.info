importance: 5

---

# How does it fail?

When an order ships, the shop's backend does this inside one request handler:

1. Update the order's status to `shipped` in PostgreSQL.
2. Call the email provider's HTTP API to send "Your order is on its way".
3. Delete the cached order page from Redis, so the next view shows the new status.
4. Return `200 OK` to the warehouse app that called it.

List at least four ways this can go wrong in production. For each, say what the customer or the business would notice. You don't need to propose fixes yet, but if one occurs to you, write it down.
