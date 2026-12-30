importance: 5

---

# The provider times out

An executor calls the payment provider for an approved $249 refund. After 10 seconds the HTTP client times out. No response arrived.

1. Did the refund happen?
2. What should the executor write to the `actions` row, and what should it do next?
3. The provider supports idempotency keys for 24 hours. The executor is down for two days, then comes back. What's the risk, and how does the design avoid it?
4. Another provider has no idempotency keys at all. How would you make the refund safe to retry?
