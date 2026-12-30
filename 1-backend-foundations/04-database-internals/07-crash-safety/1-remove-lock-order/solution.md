Every run ends with:

```
Exception in thread "main" java.util.concurrent.ExecutionException: org.postgresql.util.PSQLException: ERROR: deadlock detected
  Detail: Process 3343 waits for ShareLock on transaction 560069; blocked by process 3339.
Process 3339 waits for ShareLock on transaction 560064; blocked by process 3343.
  Hint: See server log for query details.
```

With 500 transfers among ten accounts, some transfer from A to B and another from B to A are bound to overlap: each updates its `from` account first, takes that row lock, and then waits for the other's. Postgres breaks the cycle after `deadlock_timeout` by aborting one transaction with `40P01`; `transfer` rethrows it, and the test's `f.get()` turns it into an `ExecutionException`.

The data is still correct: the aborted transaction rolled back completely, and the invariants hold if you check them. The damage is to availability: a user gets an error, and each deadlock first stalls both transactions for a second.

The protecting line was:

```java
int[] ids = {Math.min(from, to), Math.max(from, to)};   // lock order: lower id first
```

Deadlocks can also come from places you don't control (foreign-key checks, another service touching the same rows), so keep the ordering *and* wrap the whole transaction in a bounded retry for `40P01` and `40001`, like the `serializable` helper from [Isolation](info:isolation): roll back, wait a short random time, and run `transfer` again with the same idempotency key. The key makes the retry safe even if you're unsure whether the first attempt committed.
