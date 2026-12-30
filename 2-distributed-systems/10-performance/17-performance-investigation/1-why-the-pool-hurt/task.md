importance: 5

---

# How big would the pool have to be?

In the investigation, the N+1 version of `GET /orders` with a pool of 8 collapsed at 50 requests per second.

1. Using Little's law, what's the smallest pool that keeps the N+1 version stable at 50 requests per second? What p99 would you expect with a pool of 12?
2. Change the pool size to 12, run the same load, and compare with your prediction.
3. Why is "make the pool bigger" still the wrong fix?
