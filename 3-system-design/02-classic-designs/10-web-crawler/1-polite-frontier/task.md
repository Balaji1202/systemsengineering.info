importance: 5

---

# Build a polite frontier

Write `PoliteFrontier.java`, an in-memory frontier with:

- `enqueue(host, url, nowMs)`
- `lease(nowMs)`: returns the next URL whose host may be contacted now, or `null`
- `complete(lease, nowMs)`: the fetch finished; the host may be contacted again `delayMs` later

Rules: never two fetches in flight for the same host, and at least `delayMs` between the end of one fetch and the start of the next on the same host.

Test it with a simulation: 1,000 hosts (ten with 200 pages, the rest with 1 to 20), a delay of one second, 50 concurrent fetchers and fetches that take 100 to 600 ms. Assert that the rules hold, and print how long the simulated crawl took. What dominates that time?
