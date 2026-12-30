importance: 3

---

# Pick a technique per effect

A consumer of `OrderPlaced` does five things. For each, say what a duplicate delivery would do to the customer, and which technique makes it safe:

1. Send an order confirmation email.
2. Charge the customer's card through a payment provider.
3. Increment a `orders_today` counter on a dashboard.
4. Insert a row into `invoices`.
5. Publish an `InvoiceCreated` event.
