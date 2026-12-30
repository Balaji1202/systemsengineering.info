importance: 3

---

# Choose a timeout and a retry

Your service calls an inventory service. Its latency: p50 20 ms, p99 150 ms, p99.9 900 ms. Your own endpoint must answer within 500 ms. The call is a read.

Choose a timeout and a retry policy, and explain what happens to a request that hits the inventory service's p99.9.
