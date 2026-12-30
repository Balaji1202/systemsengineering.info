In `append`, just before `c.commit()`:

```java
try (var notify = c.prepareStatement("SELECT pg_notify('run_events', ?)")) {
    notify.setString(1, Long.toString(run));       // delivered only if the transaction commits
    notify.execute();
}
```

In `streamEvents`, listen once and wait for notifications instead of sleeping:

```java
try (OutputStream out = ex.getResponseBody(); var c = db();
     var listen = c.createStatement();
     var query = c.prepareStatement("""
             SELECT seq, type, data FROM run_events
             WHERE run_id = ? AND seq > ? ORDER BY seq LIMIT 100""")) {
    listen.execute("LISTEN run_events");
    var pg = c.unwrap(org.postgresql.PGConnection.class);
    // ... the same loop as before, but where it slept:
    pg.getNotifications(1_000);          // sleep until some run has a new event (at most 1 s)
```

(`getNotifications` isn't interruptible, so the `catch (InterruptedException e)` block goes away.) `RunCheck` against this version:

```
resume: 20 of 20 runs complete, no gaps, no duplicates
cancel: {"cancelled":true} in 20 ms, last event done {"status":"cancelled"}, events after cancel: 0
race: 9 cancelled, 11 succeeded, 0 with more or fewer than one final event
```

PostgreSQL delivers a notification only when the transaction that sent it commits. If we notified before committing, or outside the transaction, a stream could wake up, query, find nothing yet, and go back to sleep, missing the event until the next timeout. Notifying inside the transaction means "there is something new" is true by the time anyone hears it. The 1-second timeout is a safety net: a missed notification costs at most a second, never a stuck stream.

For thousands of streams, the problem moves: each stream still holds its own connection, just to listen. Instead, have **one** listening connection per server instance that receives every notification and wakes only the streams watching that run (for example, a map from run id to waiting streams), and let streams borrow pooled connections only for their queries. Also, every instance receives every notification for every run; at very high event rates, a broker with per-run channels (Redis pub/sub, Kafka) fits better than `NOTIFY`.
