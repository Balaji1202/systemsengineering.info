importance: 4

---

# Will the database keep up?

The 33 checkout instances from task 1 each have a HikariCP pool of 10. Each request runs 3 queries, each holding a connection for 4 ms on average. The Postgres primary has 16 cores and `max_connections = 300`; a load test showed it sustains 25,000 of these queries per second before its latency bends.

1. How many queries per second hit the database at peak? How many connections are busy on average?
2. What's wrong with the pool configuration, and what would you change?
