importance: 4

---

# Build the feed store

Implement the feed list in Redis with Jedis 8.1.0 (`redis.clients:jedis:8.1.0`), using a sorted set per user:

- `push(userId, postId)` adds a post id to a user's feed, keeps only the newest 800, and is idempotent (a redelivered event must not create a duplicate).
- `page(userId, cursor, limit)` returns up to `limit` post ids, newest first, strictly older than `cursor` (or from the top when `cursor` is `null`).

Test it: push posts 101 to 105, push 104 again, read page 1 with a limit of 2, then push 106 (a new post arriving while the user scrolls) and read pages 2 and 3 with cursors. No post may appear twice or be skipped.
