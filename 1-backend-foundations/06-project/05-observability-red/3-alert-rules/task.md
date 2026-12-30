importance: 3

---

# Write two alerts

Write PromQL expressions for two alerts, and for each give the duration it must hold (the `for` clause) and the first thing the person paged should check:

1. The API: more than 1% of requests to `/jobs` fail with a server error, measured over 5 minutes.
2. The queue: the oldest waiting job has waited more than 2 minutes.

Make sure the first one still works when there have been no 5xx responses at all yet.
