importance: 4

---

# Cache "not found"

A `findUser(long id)` method returns `Optional<String>` and queries the database every time. A scraper is requesting user 999, which doesn't exist, a thousand times.

Build a Caffeine `LoadingCache<Long, Optional<String>>` that caches found users for 10 minutes and missing users for only 5 seconds. Show how many database calls 1,000 lookups of user 999 make, and print the remaining lifetime of a found and a missing entry.

Why should the negative TTL be short?
