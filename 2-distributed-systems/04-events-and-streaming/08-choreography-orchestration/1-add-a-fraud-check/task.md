importance: 4

---

# Add a fraud check

The business wants a fraud check between reserving stock and charging the card. A suspicious order is cancelled, and its stock released.

1. Extend `OrderWorkflow.next` with a `CHECKING_FRAUD` state and the replies `FraudCleared` and `FraudSuspected`. Run it for an order that's flagged.
2. Describe the same change in the choreographed version: which services change, and which events?
3. In each version, how does support find out that order 4821 is stuck waiting for the fraud service?
