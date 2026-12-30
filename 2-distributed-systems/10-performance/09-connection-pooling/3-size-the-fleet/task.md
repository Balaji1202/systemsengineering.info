importance: 5

---

# Size the pools for a fleet

A payments service will run on 12 instances at peak (16 during a rolling deploy). At peak it handles 3,000 requests per second; each request runs one transaction that holds a connection for 4 ms on average. The Postgres primary has 8 cores and `max_connections = 200`.

1. How many connections are busy on average across the fleet?
2. What pool size per instance would you start with, and what's the total during a deploy?
3. A teammate proposes `maximumPoolSize = 50` "to be safe". What happens?
