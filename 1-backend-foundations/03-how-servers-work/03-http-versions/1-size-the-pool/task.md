importance: 5

---

# Size the pool

An order service handles 120 requests per second at peak. Each request holds a database connection for 50 ms on average, but a report endpoint, called 2 times per second, holds one for 2 seconds.

1. How many connections are in use on average?
2. The pool has 10 connections. Is that safe? What happens if the report endpoint is called 6 times per second instead?
3. Why does the answer to 1 not tell you the whole story about the pool size you need?
