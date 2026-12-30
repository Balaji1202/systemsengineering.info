importance: 3

---

# Make pool starvation visible

Add two gauges to the API's `/metrics`: the number of active connections and the number of threads waiting for a connection. Use HikariCP's `getHikariPoolMXBean()`. Then run a load test that saturates a pool of 2 and scrape `/metrics` in the middle of it.
