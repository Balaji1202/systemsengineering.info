importance: 5

---

# The double click

A bug in the new checkout page generates a fresh idempotency key on every click. A customer double-clicks "Pay" for order `A-10234`, so two `POST /v1/payments` requests arrive 80 ms apart, with different keys and the same body.

1. With the design in the article, what happens?
2. Change the design so the server protects the customer even when the client is buggy. Show the constraint.
