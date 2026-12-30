importance: 4

---

# How many requests feel the stall?

A server stalls for 300 ms once every 10 seconds; otherwise it answers in 5 ms. Users arrive independently at 500 requests per second.

1. What fraction of requests arrive during a stall? What does that predict for the p99?
2. A closed-loop test with 10 workers runs against it for 60 seconds. Roughly how many requests will it record as slow, out of how many? What p99 will it report?
