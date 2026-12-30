importance: 4

---

# Reconcile orders and payments

Finance wants a report of every order where the **items total** differs from the total of its **captured payments**. Show the order id, status, items total, and amount paid (0 when nothing was captured).

Use two CTEs, one aggregating items per order and one aggregating captured payments per order, so nothing is double-counted. Then look at the rows: are any of them real problems?
