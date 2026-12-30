importance: 3

---

# Event or command?

A teammate proposes these messages for the checkout flow. Say which are events and which are commands, fix the names and contents that are wrong, and say who should consume each one.

- `SendOrderConfirmationEmail { orderId, email }`, published by the order service to a topic everyone can read.
- `OrderPlaced { orderId, customerId, items, totalCents, occurredAt }`
- `UpdateOrdersTable { id, status, updated_at, row_version }`
- `PaymentCaptured { orderId, paymentId, amountCents }`
