Some of the ways it fails, and what people would notice:

- **The email API is slow.** The handler waits, holding a database connection and a thread. With enough shipments at once, the service runs out of both and unrelated requests fail. The warehouse app times out and shows an error even though the order *was* marked shipped.
- **The warehouse app retries after a timeout.** The handler runs again: the status update is harmless (it's already `shipped`), but the customer gets **two emails**. Step 1 is idempotent; step 2 isn't.
- **The email API fails.** If the handler then returns an error, the warehouse may retry (more duplicates, see above). If it ignores the error, the customer gets no email and nobody knows.
- **The server crashes after step 1, before step 2.** The order is `shipped`, but no email is ever sent and nothing will retry it.
- **Redis is down at step 3.** If the delete throws, the whole request fails after the database and email already changed. If it's skipped, the cached page shows "paid" instead of "shipped" until the entry expires: customers see stale status and contact support.
- **A read races with the cache delete.** Another request reads the old status from PostgreSQL just before step 1 commits and writes it back into the cache just after step 3. The cache now holds the stale page with no expiry in sight. This one is subtle; [Caching patterns](info:caching-patterns) explains it.

The pattern behind most of these: the handler mixes a database change with side effects in other systems, and there's no single transaction that covers all of them. Common fixes, all covered later, are to do the database change in a transaction, record "send the email" as a row in the same transaction ([outbox](info:outbox)) and have a worker send it with an idempotency key, and to give every cache entry a time-to-live so mistakes heal themselves.
