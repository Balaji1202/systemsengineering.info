importance: 3

---

# Size the pool with Little's law

An API handles 3,000 requests per second at peak. Each request spends on average 40 ms waiting on the database and 10 ms of CPU. The service runs on 6 instances.

1. How many requests are in flight across the service at peak? Per instance?
2. Each request holds a database connection for its 40 ms. How many connections does each instance's pool need, and how many does the database see in total?
3. One instance fails. What changes?
