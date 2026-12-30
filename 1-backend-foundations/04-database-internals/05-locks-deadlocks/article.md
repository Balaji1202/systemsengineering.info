# Locks and deadlocks

Have you used HTTP `ETag` and `If-Match` headers, or seen an editor say "this record was changed by someone else, reload"? That's **optimistic** concurrency: you remember the version you read, and your save applies only if the version is still the same. If someone got there first, the server answers `412 Precondition Failed` and you reload and retry. Databases offer that, and its opposite, **pessimistic** locking: "nobody else touch this until I'm done".

[Isolation](info:isolation) ended with a list of tools for keeping concurrent transactions correct. This article covers the two in the middle: explicit row locks, with the failure they invite, **deadlock**, and version checks. java.info's [Optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html) shows the JPA side, `@Version` and the HTTP round trip; here we look at what happens in the database underneath, and measure.

We keep using the `internals` database and its `accounts` table.

## Row locks: SELECT ... FOR UPDATE

`SELECT ... FOR UPDATE` reads rows and locks them until the transaction ends. Every other transaction that tries to update, delete, or lock those rows waits. Plain `SELECT`s don't wait: thanks to MVCC, readers still see the last committed version.

In session A:

```sql
BEGIN;
SELECT * FROM accounts WHERE id = 1 FOR UPDATE;
```

In session B, the same `UPDATE` or `FOR UPDATE` on account 1 just hangs. From a third session, you can see who is waiting for whom:

```sql
SELECT pid, pg_blocking_pids(pid) AS blocked_by, wait_event_type AS waiting_for, left(query, 55) AS query
FROM pg_stat_activity
WHERE datname = current_database() AND pid <> pg_backend_pid();
```

```
 pid  | blocked_by | waiting_for |                          query
------+------------+-------------+---------------------------------------------------------
 3142 | {}         | Client      | SELECT * FROM accounts WHERE id = 1 FOR UPDATE;
 3144 | {3142}     | Lock        | UPDATE accounts SET balance = balance + 1 WHERE id = 1;
```

Process 3144 is waiting for a lock held by 3142. Process 3142 isn't doing anything: it's `idle in transaction`, waiting for its client to send the next statement, and `query` shows the last statement it ran. When A commits or rolls back, B continues. Locks are always released at the end of the transaction, never earlier, which is one more reason to keep transactions short.

Variants you'll meet:

- `FOR UPDATE NOWAIT` fails at once instead of waiting:

  ```
  ERROR:  could not obtain lock on row in relation "accounts"
  ```

  (SQLSTATE `55P03`). Useful when waiting makes no sense, like a UI that should say "someone else is editing this".
- `FOR UPDATE SKIP LOCKED` skips rows that are locked and returns the rest. The basis of job queues, below.
- `FOR SHARE` lets other transactions take the same shared lock (several readers can hold it) but blocks writers. `FOR NO KEY UPDATE`, which a plain `UPDATE` takes when it doesn't change a key column, doesn't block inserts of rows that reference this one by foreign key.

To stop a waiting statement from waiting forever, set a limit for the transaction or the session:

```sql
SET lock_timeout = '2s';
```

A statement that can't get its lock within two seconds then fails with `55P03` and your code decides what to do.

## Deadlock: waiting in a circle

Transaction 1 moves money from account 1 to account 2: it locks account 1, then wants account 2. Transaction 2 moves money the other way: it locks account 2, then wants account 1. Each waits for a lock the other holds, forever.

![Two transactions waiting for each other](locks-deadlocks-cycle.svg)

Postgres checks for such cycles once a waiter has waited `deadlock_timeout` (1 second by default). If it finds one, it aborts one of the transactions so the other can finish. This program makes the two transfers collide on purpose:

```java
import java.sql.*;
import java.util.concurrent.*;

public class Deadlock {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/internals");

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // Moves 100 cents between two accounts, locking `first` and then `second`.
    static String transfer(int first, int second, CountDownLatch bothLocked) {
        try (var c = connect()) {
            c.setAutoCommit(false);
            try (var st = c.createStatement()) {
                st.executeUpdate("UPDATE accounts SET balance = balance - 100 WHERE id = " + first);
                bothLocked.countDown();
                bothLocked.await(2, TimeUnit.SECONDS);   // give the other transaction time to take its first lock
                st.executeUpdate("UPDATE accounts SET balance = balance + 100 WHERE id = " + second);
                c.commit();
                return "committed";
            } catch (SQLException e) {
                c.rollback();
                return "failed " + e.getSQLState() + " " + e.getMessage().lines().findFirst().orElse("");
            }
        } catch (Exception e) {
            return "error " + e;
        }
    }

    static void run(String label, int[] t1, int[] t2) throws Exception {
        var bothLocked = new CountDownLatch(2);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            Future<String> a = pool.submit(() -> transfer(t1[0], t1[1], bothLocked));
            Future<String> b = pool.submit(() -> transfer(t2[0], t2[1], bothLocked));
            System.out.println(label + ": T1 " + a.get() + " | T2 " + b.get());
        }
    }

    public static void main(String[] args) throws Exception {
        run("opposite order", new int[] {1, 2}, new int[] {2, 1});
        run("same order    ", new int[] {1, 2}, new int[] {1, 2});
    }
}
```

The latch makes both transactions take their first lock before either asks for its second. Run it with `java -cp "lib/*" Deadlock.java`:

```
opposite order: T1 committed | T2 failed 40P01 ERROR: deadlock detected
same order    : T1 committed | T2 committed
```

Which transaction gets aborted varies from run to run. The server log names the cycle:

```
ERROR:  deadlock detected
DETAIL:  Process 533 waits for ShareLock on transaction 29165; blocked by process 532.
	Process 532 waits for ShareLock on transaction 29166; blocked by process 533.
	Process 533: UPDATE accounts SET balance = balance + 100 WHERE id = 2
```

(A row lock shows up as "waits for ShareLock on transaction": a waiter waits for the transaction that holds the row to finish.)

In the second run, both transfers lock account 1 first. T2 waits at its *first* lock while T1 finishes, then proceeds. Waiting in a line is normal; waiting in a circle is a deadlock. Hence the rule:

**Always acquire locks in the same global order.** For transfers, lock the account with the lower id first, whichever direction the money flows. [The ledger](info:ledger) does exactly this. As a safety net, treat `40P01` like `40001` and retry the whole transaction (the retry loop from [Isolation](info:isolation) handles both).

Deadlocks don't need explicit `FOR UPDATE`: plain `UPDATE`s, foreign-key checks, and unique-index inserts take locks too. They usually appear only under load, a few times a day, which makes them hard to reproduce. When you see `deadlock detected` in a log, look for two code paths that touch the same rows in different orders.

## Table locks and migrations

Statements also lock whole tables, in modes that mostly don't conflict: `SELECT` takes `ACCESS SHARE`, `INSERT`/`UPDATE`/`DELETE` take `ROW EXCLUSIVE`, and they all run side by side. Many `ALTER TABLE` forms, `DROP TABLE`, `TRUNCATE`, and `VACUUM FULL` take `ACCESS EXCLUSIVE`, which conflicts with everything, even plain reads.

```warn header="The migration that took the site down"
A migration runs `ALTER TABLE orders ADD COLUMN note text;`, which is instant on its own. But a long report query is reading `orders`, so the `ALTER` waits for its lock. While it waits in the queue, every new query on `orders`, even a simple `SELECT`, queues *behind* the `ALTER`. Within seconds the connection pool is full and the site is down, all because of a one-line change. Run migrations with `SET lock_timeout = '3s';` so a blocked `ALTER` gives up quickly and can be retried, instead of blocking everyone. Tools such as Flyway ([java.info](https://balaji1202.github.io/java.info/flyway.html)) run your SQL as written; the timeout is your job.
```

## Optimistic locking: no lock, check at the end

Pessimistic locks make others wait. Optimistic locking makes nobody wait and detects conflicts afterwards. Add a version column:

```sql
ALTER TABLE accounts ADD COLUMN version bigint NOT NULL DEFAULT 0;
```

Read the row and its version, compute, and make the write conditional on the version being unchanged:

```sql
UPDATE accounts SET balance = ?, version = version + 1 WHERE id = 1 AND version = ?;
```

If it reports **0 rows updated**, someone else changed the row since you read it: read again and retry. This is what JPA's `@Version` generates. Nothing is locked between the read and the write, which can be seconds or minutes when a person is editing a form.

How does it behave under contention? Ten virtual threads each deposit 100 into the same account, retrying until their version check succeeds:

```java
static final AtomicInteger attempts = new AtomicInteger();

// Adds `amount` to account 1, retrying until the version check succeeds.
static void deposit(long amount) throws SQLException {
    try (var c = connect()) {
        while (true) {
            attempts.incrementAndGet();
            long balance, version;
            try (var rs = c.createStatement().executeQuery(
                    "SELECT balance, version FROM accounts WHERE id = 1")) {
                rs.next();
                balance = rs.getLong(1);
                version = rs.getLong(2);
            }
            try (var ps = c.prepareStatement(
                    "UPDATE accounts SET balance = ?, version = version + 1 WHERE id = 1 AND version = ?")) {
                ps.setLong(1, balance + amount);
                ps.setLong(2, version);
                if (ps.executeUpdate() == 1) {
                    return;              // nobody changed the row since we read it
                }
            }                            // 0 rows: someone else won, read again
        }
    }
}
```

The full program (`Optimistic.java`) resets the account to 10000, submits the deposits to a virtual-thread executor, and prints the result. Three typical runs:

```
10 deposits of 100: balance 11000, version 10, attempts 48
10 deposits of 100: balance 11000, version 10, attempts 50
10 deposits of 100: balance 11000, version 10, attempts 50
```

Always correct, never a lost update. But it took about 50 attempts for 10 successes: roughly 40 reads and writes thrown away. With 50 concurrent deposits a typical run needed **650 attempts**. With rare conflicts, optimistic locking is nearly free; on a hot row, most of the work is wasted, and a real version would need backoff between attempts. For a hot row, use an atomic `UPDATE ... SET balance = balance + ?` or lock it.

## Job queues with SKIP LOCKED

One variant earns its own name. Many backends keep work in a `jobs` table, with several workers claiming rows. With plain `FOR UPDATE`, every worker locks the *same* first ready job, and all but one wait: correct, but the workers queue behind each other. Adding `SKIP LOCKED` makes each worker pass over rows that others have locked and take the next free one, so four workers really run four jobs at once:

```sql
SELECT id FROM jobs WHERE status = 'ready'
ORDER BY id LIMIT 1
FOR UPDATE SKIP LOCKED;
```

That's a job queue in plain Postgres. [A reliable job worker](info:job-worker) builds one in full, with a short claim transaction instead of a lock held for the whole job, and measures it under failures.

## Advisory locks

Sometimes the thing to protect isn't a row: "only one instance may run the nightly billing job", or "one import per customer at a time". **Advisory locks** are named locks (a 64-bit number) that Postgres holds for you without attaching them to any table:

```sql
SELECT pg_try_advisory_lock(42);    -- true if we got it, false if someone else holds it
-- ... do the work ...
SELECT pg_advisory_unlock(42);
```

The session-level variant above is held until unlocked or until the connection closes; `pg_advisory_xact_lock` is released at the end of the transaction. With a connection pool, prefer the transaction-level one: a session lock on a pooled connection outlives your code's interest in it.

## Choosing

| Situation | Use |
|---|---|
| A counter or balance change computable in SQL | atomic `UPDATE ... SET n = n + ?` |
| Decide from a row's current value, then write it, quickly | `SELECT ... FOR UPDATE` in a short transaction |
| Several rows: transfers, inventory across warehouses | `FOR UPDATE` in a fixed global order, retry on `40P01` |
| A user edits a record for minutes | optimistic version check |
| Many workers taking work from a table | `FOR UPDATE SKIP LOCKED` (then leases) |
| "Only one at a time" for something that isn't a row | advisory lock |

## What goes wrong in real systems

- **Inconsistent lock order**, producing deadlocks that appear only under production load.
- **Holding locks across slow work.** An HTTP call, an email, a file upload inside a locking transaction: everyone else queues behind the lock, the pool drains, and the slowness spreads to unrelated requests.
- **Unbounded waits.** No `lock_timeout` or `statement_timeout`, so one stuck transaction stalls every request that touches its rows.
- **Optimistic locking without a retry, or with an endless one.** Return a clear conflict (`409` or `412`) to the client, or retry a few times with backoff.
- **DDL without `lock_timeout`**, as in the warning above.

## Summary

- `SELECT ... FOR UPDATE` locks rows until the transaction ends; writers and lockers wait, plain readers don't. `NOWAIT` fails instead of waiting, `lock_timeout` bounds the wait, and `pg_blocking_pids` shows who blocks whom.
- A deadlock is a cycle of waits. Postgres breaks it by aborting one transaction with `40P01`. Prevent it by locking in a consistent order (lowest id first), and retry as a safety net.
- `ALTER TABLE` and similar statements take table locks that block everything, and a waiting `ALTER` blocks everyone behind it. Use `lock_timeout` for migrations.
- Optimistic locking (`WHERE version = ?`, check the update count) never blocks, and wastes work under contention: about 50 attempts for 10 concurrent deposits here.
- `FOR UPDATE SKIP LOCKED` lets many workers claim different rows without waiting: a job queue in plain Postgres.
- Advisory locks protect things that aren't rows.
