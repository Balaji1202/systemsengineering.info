# Transactions and isolation

Two requests arrive at the same moment to add stock to the same product. Each one does this:

```java
int stock = readStock(productId);      // both read 10
writeStock(productId, stock + 5);      // both write 15; the answer should be 20
```

The code reads a value, computes a new one, and writes it back, assuming nothing changed in between. When two updates overlap, one is lost; when the value is a balance, that loses money. No client-side check can prevent it: two browser tabs, a retrying mobile network, or two servers behind a load balancer will run your code concurrently whatever the client does.

A transaction is the database's tool for this. [Transactions](https://balaji1202.github.io/java.info/transactions.html) on java.info explains ACID and how Spring's `@Transactional` starts and commits one. Atomicity and durability come from the write-ahead log you saw in [How Postgres stores data](info:postgres-storage). This article is about the subtle letter, **I**: isolation. What exactly can one transaction see of another that runs at the same time, and which bugs does that leave to you?

## Isolation levels

Perfect isolation means every transaction behaves as if it ran alone, one after another. That's expensive, so SQL defines weaker **isolation levels**, each allowing certain anomalies. Postgres implements three:

- **Read Committed** (the default): each *statement* sees the data committed before that statement started.
- **Repeatable Read**: the whole *transaction* sees one snapshot, taken at its first statement.
- **Serializable**: like Repeatable Read, and Postgres also checks that the result is one some serial order could have produced, aborting a transaction when it isn't.

Both are built on the snapshots from the [MVCC section](info:postgres-storage): Read Committed takes a fresh snapshot per statement, Repeatable Read keeps one per transaction.

Set the level when you begin a transaction:

```sql
BEGIN ISOLATION LEVEL REPEATABLE READ;
```

or in JDBC with `connection.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ)` before the first statement.

## Seeing the anomalies

Anomalies need two transactions running at the same time. You can reproduce each one with two psql sessions side by side, following the tables below. To make them repeatable, we also run them from one Java program that opens two connections and interleaves their statements step by step on a single thread.

We use the `accounts` table from [How Postgres stores data](info:postgres-storage) in the `internals` database. The program's helpers:

```java
import java.sql.*;

public class Anomalies {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/internals");

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // A connection whose statements run in one transaction at the given level.
    static Connection open(int isolation) throws SQLException {
        Connection c = connect();
        c.setAutoCommit(false);
        c.setTransactionIsolation(isolation);
        return c;
    }

    static long balance(Connection c) throws SQLException {
        try (var rs = c.createStatement().executeQuery("SELECT balance FROM accounts WHERE id = 1")) {
            rs.next();
            return rs.getLong(1);
        }
    }

    static void exec(Connection c, String sql) throws SQLException {
        try (var st = c.createStatement()) {
            st.execute(sql);
        }
    }

    static void reset() throws SQLException {
        try (var c = connect()) {
            exec(c, "UPDATE accounts SET balance = 10000 WHERE id = 1");
        }
    }

    // ... one method per anomaly, shown below ...
}
```

Paste each method below into the class as you read, and give it a `main` that calls them at the levels shown in the outputs:

```java
public static void main(String[] args) throws SQLException {
    nonRepeatableRead(Connection.TRANSACTION_READ_COMMITTED, "READ COMMITTED");
    nonRepeatableRead(Connection.TRANSACTION_REPEATABLE_READ, "REPEATABLE READ");
    lostUpdate(Connection.TRANSACTION_READ_COMMITTED, "READ COMMITTED");
    lostUpdate(Connection.TRANSACTION_REPEATABLE_READ, "REPEATABLE READ");
    writeSkew(Connection.TRANSACTION_REPEATABLE_READ, "REPEATABLE READ");
    writeSkew(Connection.TRANSACTION_SERIALIZABLE, "SERIALIZABLE");
}
```

`writeSkew` needs the `on_call` table from its section; create it in psql before the first run. Put the PostgreSQL driver in `lib` as in [SQL from Java](info:sql-from-java), and run the program with `java -cp "lib/*" Anomalies.java`. Concatenating values into SQL, as some methods below do, is fine for numbers the program itself computed; anything from outside belongs in a `PreparedStatement` parameter.

### Non-repeatable read

A transaction reads a value twice and gets two different answers, because another transaction committed a change in between.

| Step | Session A | Session B |
|---|---|---|
| 1 | `BEGIN;` `SELECT balance FROM accounts WHERE id = 1;` → 10000 | |
| 2 | | `UPDATE accounts SET balance = 99900 WHERE id = 1;` (autocommit) |
| 3 | `SELECT balance FROM accounts WHERE id = 1;` → ? | |

```java
static void nonRepeatableRead(int level, String name) throws SQLException {
    reset();
    try (var a = open(level); var b = open(level)) {
        long first = balance(a);
        exec(b, "UPDATE accounts SET balance = 99900 WHERE id = 1");
        b.commit();
        long second = balance(a);
        a.commit();
        System.out.printf("%-16s first read %d, second read %d%n", name, first, second);
    }
}
```

Run at both levels:

```
READ COMMITTED   first read 10000, second read 99900
REPEATABLE READ  first read 10000, second read 10000
```

At Read Committed the second `SELECT` takes a new snapshot and sees B's commit. At Repeatable Read, A keeps the snapshot from its first statement for the whole transaction.

Is the Read Committed behavior a bug? Only if your code assumes two reads agree: a report that sums balances in one query and lists them in another, say, can then show a total that doesn't match its lines. Repeatable Read gives such a read-only transaction a consistent view of the whole database.

### Lost update

Two transactions read the same value, each computes a new value from what it read, and the second write overwrites the first. This is the stock example from the start of the article.

| Step | Session A | Session B |
|---|---|---|
| 1 | `BEGIN;` read balance → 10000 | |
| 2 | | `BEGIN;` read balance → 10000 |
| 3 | write 11000, `COMMIT;` | |
| 4 | | write 11000, `COMMIT;` |

```java
static void lostUpdate(int level, String name) throws SQLException {
    reset();
    try (var a = open(level); var b = open(level)) {
        long seenByA = balance(a);
        long seenByB = balance(b);
        exec(a, "UPDATE accounts SET balance = " + (seenByA + 1000) + " WHERE id = 1");
        a.commit();
        try {
            exec(b, "UPDATE accounts SET balance = " + (seenByB + 1000) + " WHERE id = 1");
            b.commit();
        } catch (SQLException e) {
            b.rollback();
            System.out.printf("%-16s B failed: %s %s%n", name, e.getSQLState(), e.getMessage());
        }
    }
    try (var c = open(Connection.TRANSACTION_READ_COMMITTED)) {
        System.out.printf("%-16s two +1000 deposits on 10000 -> %d%n", name, balance(c));
    }
}
```

```
READ COMMITTED   two +1000 deposits on 10000 -> 11000
REPEATABLE READ  B failed: 40001 ERROR: could not serialize access due to concurrent update
REPEATABLE READ  two +1000 deposits on 10000 -> 11000
```

At Read Committed, both deposits "succeed" and one of them vanishes without any error. At Repeatable Read, Postgres notices that B is about to overwrite a row that changed after B's snapshot and refuses with SQLSTATE `40001`, a **serialization failure**. The balance is still 11000, but now B knows: it can retry, read 11000, and write 12000.

The simplest fix needs no special level. Let the database do the arithmetic on the current value:

```sql
UPDATE accounts SET balance = balance + 1000 WHERE id = 1;
```

`UPDATE` locks the row it changes, so a second concurrent `UPDATE` of the same row waits for the first to commit, then re-reads the row and applies `+ 1000` to the new value. Task 2 below runs 20 concurrent deposits both ways: the read-modify-write version loses most of them; the atomic one loses none. When the new value can't be computed in SQL (it depends on an API call, or complex logic), lock the row while you think with `SELECT ... FOR UPDATE`, or detect the conflict with a version column; both are in [Locks and deadlocks](info:locks-deadlocks).

### Write skew

The sneakiest anomaly. Rule: *at least one engineer must stay on call*. Asha and Ravi are both on call, and both want to go off call at the same moment. Each checks the rule, sees it's fine, and removes themselves:

```sql
CREATE TABLE on_call (engineer text PRIMARY KEY, on_call boolean NOT NULL);
INSERT INTO on_call VALUES ('asha', true), ('ravi', true);
```

| Step | Session A (Asha) | Session B (Ravi) |
|---|---|---|
| 1 | `BEGIN ISOLATION LEVEL REPEATABLE READ;` count on call → 2 | |
| 2 | | `BEGIN ISOLATION LEVEL REPEATABLE READ;` count on call → 2 |
| 3 | `UPDATE on_call SET on_call = false WHERE engineer = 'asha';` | |
| 4 | | `UPDATE on_call SET on_call = false WHERE engineer = 'ravi';` |
| 5 | `COMMIT;` | `COMMIT;` |

```java
static void writeSkew(int level, String name) throws SQLException {
    try (var c = connect()) {
        exec(c, "UPDATE on_call SET on_call = true");
    }
    try (var a = open(level); var b = open(level)) {
        String[] result = new String[2];
        Connection[] sessions = {a, b};
        String[] names = {"asha", "ravi"};
        int[] seen = new int[2];
        for (int i = 0; i < 2; i++) {            // both check the rule first
            try (var rs = sessions[i].createStatement()
                    .executeQuery("SELECT count(*) FROM on_call WHERE on_call")) {
                rs.next();
                seen[i] = rs.getInt(1);
            }
        }
        for (int i = 0; i < 2; i++) {            // then both act on what they saw
            try {
                if (seen[i] >= 2) {
                    exec(sessions[i], "UPDATE on_call SET on_call = false WHERE engineer = '" + names[i] + "'");
                }
                sessions[i].commit();
                result[i] = "committed";
            } catch (SQLException e) {
                sessions[i].rollback();
                result[i] = "failed " + e.getSQLState();
            }
        }
        System.out.printf("%-16s asha %s, ravi %s%n", name, result[0], result[1]);
    }
    try (var c = connect();
         var rs = c.createStatement().executeQuery("SELECT count(*) FROM on_call WHERE on_call")) {
        rs.next();
        System.out.printf("%-16s engineers still on call: %d%n", name, rs.getInt(1));
    }
}
```

```
REPEATABLE READ  asha committed, ravi committed
REPEATABLE READ  engineers still on call: 0
```

Nobody is on call. The two transactions updated *different* rows, so there was no conflict for Repeatable Read to detect: each made a correct decision from a snapshot that the other transaction made false. Neither overwrote anything, and the rule is still broken. The same shape appears everywhere: two bookings for the last seat checked against a count, two withdrawals checked against a shared limit, two usernames checked for uniqueness by a `SELECT`.

### Serializable stops write skew

Run the same method at `TRANSACTION_SERIALIZABLE`:

```
SERIALIZABLE     asha committed, ravi failed 40001
SERIALIZABLE     engineers still on call: 1
```

Postgres's **Serializable Snapshot Isolation** tracks which rows each transaction read and wrote. When it finds a pattern that no one-after-another order could produce (here: Asha's decision depended on Ravi's row and the other way round), it aborts one transaction. Ravi's `UPDATE` failed with:

```
ERROR: could not serialize access due to read/write dependencies among transactions
  Detail: Reason code: Canceled on identification as a pivot, during write.
  Hint: The transaction might succeed if retried.
```

The hint is the deal Serializable offers: **your code must retry**. On the retry Ravi's transaction sees only one engineer on call and correctly refuses. Task 1 below builds that retry loop.

## Isolation levels in Postgres at a glance

| Level | Non-repeatable read | Phantom read | Lost update (read, then write) | Write skew |
|---|---|---|---|---|
| Read Committed (default) | possible | possible | possible, silently | possible |
| Repeatable Read | prevented | prevented | prevented: second writer gets `40001` | possible |
| Serializable | prevented | prevented | prevented | prevented: one transaction gets `40001` |

A **phantom read** is a re-run query returning new rows that match its condition; snapshots prevent it in Postgres's Repeatable Read, although the SQL standard allows it at that level. And Postgres never shows **dirty reads** (another transaction's uncommitted changes): it accepts `READ UNCOMMITTED` but treats it as Read Committed. Other databases differ in these details; MySQL's default, for example, is Repeatable Read with different semantics.

```warn header="Every 40001 needs a retry"
Repeatable Read and Serializable turn concurrency bugs into errors. That's only an improvement if your code catches SQLSTATE `40001` and retries the *whole* transaction, from its first read, a bounded number of times with a short random delay. Without that, users see random 500 errors under load. Spring's `@Transactional` doesn't retry for you; see Task 1.
```

## Choosing a level

Higher isolation isn't simply better. It costs retries, wasted work, and under heavy contention, throughput. Work through these in order and stop at the first that protects your rule:

1. **A constraint.** `CHECK (balance >= 0)`, `UNIQUE`, foreign keys, and exclusion constraints are checked by the database on every write, atomically, however many requests race. They're the cheapest and most reliable guard, and [the ledger](info:ledger) leans on them.
2. **An atomic statement.** `UPDATE ... SET balance = balance + ?`, `INSERT ... ON CONFLICT`, `UPDATE ... WHERE status = 'pending'` (and check the row count).
3. **Explicit locking** of the rows you read before deciding: `SELECT ... FOR UPDATE` ([Locks and deadlocks](info:locks-deadlocks)). For write skew, lock *all* the rows your decision depends on.
4. **Serializable** for the transactions whose rules can't be expressed any other way, with a retry loop.

Read Committed plus the first three covers most applications.

## What goes wrong in real systems

- **Read-modify-write in application code**: `account = repo.find(id); account.setBalance(account.getBalance() + x); repo.save(account)`. Under concurrency, a lost update. JPA's `@Version` turns it into an error instead ([Optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html)).
- **Check-then-act**: "if no booking exists, insert one". Two requests both see none. Use a unique constraint and `INSERT ... ON CONFLICT`.
- **Long transactions**: the longer a transaction runs, the more likely it collides, and the longer it holds back VACUUM. Never wait for a user, an HTTP call, or a queue inside one.
- **Serializable without retries**: random failures in production that never show up in single-user tests.
- **Assuming the ORM made it one transaction**: without a surrounding transaction, each repository call commits on its own.

## Summary

- Isolation decides what concurrent transactions see of each other. Postgres offers Read Committed (default; a snapshot per statement), Repeatable Read (a snapshot per transaction), and Serializable (Repeatable Read plus detection of non-serial outcomes).
- A lost update (read, compute, write back) is silent at Read Committed. Fix it with an atomic `UPDATE ... SET x = x + ?`, a row lock, or a version check; Repeatable Read turns it into a `40001` error.
- Write skew (two transactions decide from overlapping reads and write different rows) passes Repeatable Read. Serializable prevents it by aborting one transaction.
- Errors with SQLSTATE `40001` mean "retry the whole transaction". Any code using Repeatable Read or Serializable for writes needs a bounded retry loop.
- Reach for constraints and atomic statements first, explicit locks next, Serializable for the rest.
