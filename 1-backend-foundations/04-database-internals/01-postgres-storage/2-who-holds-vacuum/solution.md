VACUUM can't remove versions that an open transaction's snapshot might still need, so look for the oldest open transactions:

```sql
SELECT pid,
       usename,
       state,
       now() - xact_start AS open_for,
       left(query, 60)    AS last_query
FROM pg_stat_activity
WHERE xact_start IS NOT NULL
  AND pid <> pg_backend_pid()
ORDER BY xact_start;
```

With a session left after `BEGIN; SELECT count(*) FROM accounts;`, the result looks like this:

```
 pid  | usename  |        state        |    open_for     |          last_query
------+----------+---------------------+-----------------+-------------------------------
 4211 | postgres | idle in transaction | 00:03:12.48121  | SELECT count(*) FROM accounts;
```

`idle in transaction` is the tell-tale state: the session did something, didn't commit, and is now waiting for its client. `backend_xmin` in the same view shows which snapshot each session holds, if you want to be precise.

To end that session right now: `SELECT pg_terminate_backend(4211);`. Its transaction rolls back.

To prevent it:

- Set `idle_in_transaction_session_timeout` (for example `'5min'` for the application's role) so the server ends sessions that sit idle inside a transaction.
- Keep transactions short in application code: no HTTP calls, user input, or long computations between `BEGIN` and `COMMIT`. With a pool, always commit or roll back before returning the connection.
- Alert on the age of the oldest open transaction. It's one of the most useful Postgres health metrics.

Replication slots and prepared transactions can hold back VACUUM in the same way; `pg_replication_slots` and `pg_prepared_xacts` show them.
