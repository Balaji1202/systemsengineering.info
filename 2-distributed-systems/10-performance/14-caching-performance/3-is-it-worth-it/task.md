importance: 4

---

# Would you add a cache?

For each endpoint, decide whether a cache is worth it and where, with a rough calculation.

1. `GET /products/{id}`: 50 ms from the database, 2,000 requests per second, product data changes a few times a day, a small set of products gets most views.
2. `GET /me/cart`: 15 ms, each user reads their own cart a few times per session, and it changes on every add to cart.
3. `GET /search?q=...`: 300 ms, queries are mostly unique (only 5% repeat within an hour).
