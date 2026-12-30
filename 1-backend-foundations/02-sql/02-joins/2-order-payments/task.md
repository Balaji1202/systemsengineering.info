importance: 4

---

# Orders and their payments

Write a query that lists **every** order (all ten) with the customer's name, the order status, and the amount and status of its **captured** payment, if there is one. Orders without a captured payment should still appear, with `NULL`s in the payment columns. Sort by order id.

Order 4 has a failed payment and a captured one. Make sure it appears only once.
