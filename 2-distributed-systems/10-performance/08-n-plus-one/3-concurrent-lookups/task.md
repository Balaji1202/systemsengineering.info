importance: 3

---

# Sum or maximum?

A page needs three independent pieces of data: the user's profile (a query that takes about 20 ms), their cart (30 ms), and recommendations (50 ms). Simulate them with `SELECT pg_sleep(0.02)` and so on.

Measure the time to get all three one after another, and then concurrently with virtual threads. Predict both numbers first.
