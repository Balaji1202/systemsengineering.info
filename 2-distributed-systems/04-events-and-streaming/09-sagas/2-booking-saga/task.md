importance: 3

---

# Design a booking saga

A travel site books a flight, a hotel and a rental car, and charges the customer once for all three. The flight is non-refundable once ticketed; the hotel and car can be cancelled free of charge.

1. Choose the order of the steps, and say where the pivot is.
2. Write the compensation for each step before the pivot.
3. Name the idempotency key for each command.
4. Say what the orchestrator does if the hotel booking times out.
5. Say what the customer sees on the site while the saga is between steps.
