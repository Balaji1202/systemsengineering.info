**1. Two charges.** The idempotency key is the only thing that ties requests together, and the keys differ. Both requests insert a payment row, both call the provider with different payment IDs as references, and the provider (correctly, from its point of view) charges twice. Reconciliation will show two captured payments for one order, but only after the customer has noticed.

**2. Make "one active payment per order" a database rule.** The business rule is that an order is paid once. Put it in the schema with a partial unique index:

```sql
CREATE UNIQUE INDEX one_active_payment_per_order
    ON payments (merchant_id, order_id)
    WHERE status IN ('created', 'pending_confirmation', 'captured');
```

Now the second insert fails with a unique violation. The API catches it, loads the existing active payment for the order, and returns it (`200` with its current status) or a `409 Conflict` saying a payment for this order is already in progress. The provider is called once.

Failed payments are excluded from the index on purpose: after a decline, the customer must be able to try again with another card, which creates a new payment row for the same order.

Idempotency keys protect against *retries of the same request*. Business-level uniqueness protects against *duplicate intents*. You want both: keys are generic, and the order constraint encodes what "duplicate" means for this business. In the client, disable the button after the first click too, but never rely on it.
