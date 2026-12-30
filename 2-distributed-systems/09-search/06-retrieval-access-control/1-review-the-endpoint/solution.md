1. **The tenant comes from the request body.** Any user can send another tenant's id. Take the tenant from the verified session (`user.tenantId()`), and ignore or reject a tenant in the body.
2. **The tenant is concatenated into the SQL.** Even as an `int` it sets the pattern for an injection bug. Use a bind parameter, or better, let a row-level security policy add the condition.
3. **Group permissions are checked after the search.** The top `k` rows of the tenant are fetched, then filtered in Java, so a user with narrow permissions gets few or no results, and forbidden rows have already reached application memory. Put the group check in the query, ideally as an RLS policy with deny-by-default settings set per transaction.
4. **The service connects as the table owner.** The owner bypasses RLS unless the table has `FORCE ROW LEVEL SECURITY`. Log in as a dedicated role that is not the owner, not a superuser, and has no `BYPASSRLS`.
5. **The log line writes every retrieved row, including forbidden ones,** into the logs, where everyone with log access can read them. Log ids and counts, after filtering, not bodies.
6. **The cache key is only the question.** The next user from a different tenant who asks the same question gets this user's results. The key must include everything the permission check depends on: tenant, groups, and user if per-user sharing exists. Or don't cache results across users at all.
7. **`k` comes from the client unbounded.** Not a leak by itself, but `k = 100000` turns the endpoint into a data export and a denial-of-service. Cap it.
8. **`title` is returned with the hits.** After the fixes above, only visible rows are returned, so this is fine. Without them, titles of forbidden documents would leak even if bodies were hidden.

Then add the two-user test for this endpoint, and a test that a tenant id in the request body has no effect.
