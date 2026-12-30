importance: 5

---

# What happened to the order?

A checkout service sends `POST /payments` to a payment service with a 2-second timeout. For each case, say what the checkout service sees, whether the customer was charged, and what the checkout service should do next.

1. The request is dropped by a load balancer before it reaches the payment service.
2. The payment service charges the card, and its response is lost.
3. The payment service is in a 3-second garbage-collection pause, then charges the card.
4. The payment service replies "card declined" in 100 ms.
