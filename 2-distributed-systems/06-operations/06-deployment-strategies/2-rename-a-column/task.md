importance: 5

---

# Rename a column without downtime

The orders service stores the order amount in `orders.amount` as a `numeric(10,2)` in euros. You need to replace it with `orders.amount_cents bigint`, to avoid rounding problems. The service runs 4 replicas with rolling updates, and the table has 80 million rows.

Write the plan: each release in order, what the code reads and writes in it, any database statements, what you verify before moving to the next step, and where a rollback is still possible.
