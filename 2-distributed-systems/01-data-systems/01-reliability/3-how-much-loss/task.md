importance: 3

---

# How much loss can you afford?

For each kind of data in an online store, decide how much acknowledged data you could afford to lose in a database crash, and whether you'd use `synchronous_commit = on` or `off` for its writes. One sentence of reasoning each.

1. Card payments.
2. Product page views, used for a "trending" widget.
3. A user's saved theme preference (light or dark).
4. Items added to a shopping cart.
