importance: 5

---

# Could you rebuild it?

An online shop wants to keep four things in Redis:

1. Rendered product pages, built from PostgreSQL data.
2. Login sessions. The shop has no other record of who is logged in.
3. A list of "send this email" jobs, created when orders are placed. Nothing else records them.
4. A per-minute request counter for each API key, used by a rate limiter.

For each one, say whether it could be rebuilt if Redis lost it, and choose an eviction policy and a persistence setting. Would you put all four on one Redis server?
