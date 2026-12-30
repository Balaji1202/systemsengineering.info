importance: 3

---

# Scaling up a cache

A product cache runs on 4 Redis servers, with keys assigned by the application. The cache hit rate is 95%, and the database behind it handles 2,000 queries per second at that hit rate, with a capacity of about 6,000. Traffic is growing, so the team adds a fifth server.

Estimate the database load in the minutes after the change with `hash(key) % N`, and with consistent hashing (200 virtual nodes per server).
