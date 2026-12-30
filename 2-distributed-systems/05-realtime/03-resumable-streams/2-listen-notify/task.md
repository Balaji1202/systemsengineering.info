importance: 3

---

# Wake streams instead of polling

Every open stream queries the database ten times a second, even when nothing happens. Change `RunServer` so that streams wait for a PostgreSQL notification instead:

- `append` sends `pg_notify('run_events', <run id>)` in its transaction,
- the stream runs `LISTEN run_events` on its connection, and instead of `Thread.sleep(100)` waits for a notification with the driver's `PGConnection.getNotifications(timeoutMillis)`.

Run `RunCheck` against it. Why is it important that the notification is sent inside the transaction? What would you change before serving thousands of streams this way?
