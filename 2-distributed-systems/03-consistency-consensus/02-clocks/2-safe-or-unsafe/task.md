importance: 3

---

# Safe or unsafe?

For each use of the wall clock, say whether it's safe, and if not, what to use instead.

1. Sorting comments on a post by the `created_at` set by whichever app server handled the request.
2. Showing "last seen 5 minutes ago" on a profile.
3. A worker decides that its 30-second lease is still valid by comparing `Instant.now()` with the `lease_until` it read from the database 20 seconds ago.
4. Measuring how long an HTTP call took for a latency metric, with `System.currentTimeMillis()` before and after.
5. Deleting files older than 30 days in a nightly job.
