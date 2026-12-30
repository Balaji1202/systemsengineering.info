importance: 4

---

# An atomic token reservation

The `reserve` method in the article does `INCRBY`, checks the result, and does `DECRBY` if it went over. Between the two commands, other gateway instances see the inflated counter.

1. Describe a concrete case where this rejects a request that should have been admitted.
2. Rewrite `reserve` as a Redis Lua script that checks and increments atomically, and call it from Java with Jedis. Start Redis with `docker run -d --name redis-lab -p 6379:6379 redis:8`.
3. Run three reservations of 38,000 tokens against a limit of 100,000.
