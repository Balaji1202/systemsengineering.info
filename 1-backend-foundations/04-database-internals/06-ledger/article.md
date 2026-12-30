# Project: a double-entry ledger

A customer clicks "Pay". The request is slow, the spinner keeps going, they click again, and the phone's network layer quietly retries as well. Your backend may receive the same payment instruction three times. It must move the money exactly once, never overdraw an account, and never lose a cent while hundreds of other transfers run at the same moment.

This is the classic test of whether someone understands databases, and the heart of every payments system. Here you build it with everything from this chapter: atomic updates, constraints, a consistent lock order, and a transaction around the lot. Then you test it the only way that counts for concurrent code: hit it with 500 concurrent transfers and check invariants.

## Design before code

Three ideas make a ledger trustworthy.

**Double entry.** Every transfer is recorded as two **entries** that sum to zero: a debit (negative) on one account and a credit (positive) on the other. Money moves; it's never created or destroyed. Entries are **append-only**: you never edit history; a correction is a new transfer.

**Idempotency keys.** The client generates a unique key for each payment *intent*, for example a UUID created when the checkout page loads, and sends it with every attempt, including retries. The server records the key with the transfer, and a second request with the same key does nothing. This is the `Idempotency-Key` header that payment APIs use. [Reliability patterns](info:reliability-patterns#idempotency), later in this part, makes this the general tool for safe retries.

**Constraints as the last line of defense.** `CHECK (balance >= 0)` means no bug, however subtle, can commit an overdraft. The database enforces it on every write, atomically, whatever the application thought it checked.

## Schema

Create a database for it, then the tables:

```bash
docker exec -it se-postgres psql -U postgres -c 'CREATE DATABASE ledger'
docker exec -it se-postgres psql -U postgres -d ledger
```

```sql
CREATE TABLE accounts (
    id      int PRIMARY KEY,
    balance bigint NOT NULL CHECK (balance >= 0)
);
CREATE TABLE transfers (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    idem_key   text   NOT NULL UNIQUE,
    from_id    int    NOT NULL REFERENCES accounts (id),
    to_id      int    NOT NULL REFERENCES accounts (id),
    amount     bigint NOT NULL CHECK (amount > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (from_id <> to_id)
);
CREATE TABLE entries (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transfer_id bigint NOT NULL REFERENCES transfers (id),
    account_id  int    NOT NULL REFERENCES accounts (id),
    amount      bigint NOT NULL          -- negative = debit, positive = credit
);
CREATE INDEX entries_account_idx ON entries (account_id);

INSERT INTO accounts SELECT g, 100000 FROM generate_series(1, 10) g;
```

Ten accounts with 1,000.00 each, stored as **integer cents** in a `bigint`, and a `long` in Java. Never use `double` for money: `0.1 + 0.2` isn't `0.3` in binary floating point. (The `shop` database uses `numeric(10,2)`, which is exact too; integers are simpler and faster when you only need cents.)

## Setup

The program uses a connection pool, HikariCP ([Connection pools](https://balaji1202.github.io/java.info/connection-pool.html) on java.info explains what it does). In a Maven project:

```xml
<dependency>
    <groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId>
    <version>42.7.15</version>
</dependency>
<dependency>
    <groupId>com.zaxxer</groupId>
    <artifactId>HikariCP</artifactId>
    <version>7.1.0</version>
</dependency>
<dependency>
    <groupId>org.slf4j</groupId>
    <artifactId>slf4j-simple</artifactId>
    <version>2.0.17</version>
</dependency>
```

For single-file runs, copy the jars into `lib` next to the PostgreSQL driver from [SQL from Java](info:sql-from-java):

```bash
mvn dependency:copy -Dartifact=com.zaxxer:HikariCP:7.1.0 -DoutputDirectory=lib
mvn dependency:copy -Dartifact=org.slf4j:slf4j-api:2.0.17 -DoutputDirectory=lib
mvn dependency:copy -Dartifact=org.slf4j:slf4j-simple:2.0.17 -DoutputDirectory=lib
```

## The transfer

All code below goes into one file, `Ledger.java`:

```java
import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;

import javax.sql.DataSource;
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;

public class Ledger {

    enum Result { OK, DUPLICATE, INSUFFICIENT_FUNDS }

    static Result transfer(DataSource ds, String key, int from, int to, long amount) throws SQLException {
        try (Connection c = ds.getConnection()) {
            c.setAutoCommit(false);                      // everything below is one transaction
            try {
                long transferId;
                try (var ps = c.prepareStatement("""
                        INSERT INTO transfers (idem_key, from_id, to_id, amount) VALUES (?, ?, ?, ?)
                        ON CONFLICT (idem_key) DO NOTHING
                        RETURNING id""")) {
                    ps.setString(1, key);
                    ps.setInt(2, from);
                    ps.setInt(3, to);
                    ps.setLong(4, amount);
                    try (var rs = ps.executeQuery()) {
                        if (!rs.next()) {                // the key exists: this request was already applied
                            c.rollback();
                            return Result.DUPLICATE;
                        }
                        transferId = rs.getLong(1);
                    }
                }
                int[] ids = {Math.min(from, to), Math.max(from, to)};   // lock order: lower id first
                for (int id : ids) {
                    long delta = id == from ? -amount : amount;
                    try (var ps = c.prepareStatement("UPDATE accounts SET balance = balance + ? WHERE id = ?")) {
                        ps.setLong(1, delta);
                        ps.setInt(2, id);
                        ps.executeUpdate();
                    }
                    try (var ps = c.prepareStatement(
                            "INSERT INTO entries (transfer_id, account_id, amount) VALUES (?, ?, ?)")) {
                        ps.setLong(1, transferId);
                        ps.setInt(2, id);
                        ps.setLong(3, delta);
                        ps.executeUpdate();
                    }
                }
                c.commit();
                return Result.OK;
            } catch (SQLException e) {
                c.rollback();
                if ("23514".equals(e.getSQLState())) {   // check_violation: balance would go negative
                    return Result.INSUFFICIENT_FUNDS;
                }
                throw e;
            }
        }
    }
```

Read it as a story:

1. **Insert the transfer with its key.** If the key already exists, `ON CONFLICT DO NOTHING` inserts nothing and `RETURNING` returns no row: a repeat, so we stop. Two identical requests arriving at the same instant can't both get past this line. The unique index makes the second insert wait until the first transaction ends; if the first committed, the second sees the conflict.
2. **Update both accounts, lower id first.** `balance = balance + ?` is computed by the database on the current value under the row lock, so there's no lost update ([Isolation](info:isolation)). Locking in a fixed order means two transfers between the same accounts in opposite directions queue instead of deadlocking ([Locks and deadlocks](info:locks-deadlocks)).
3. **If the debit would make a balance negative,** the `CHECK` constraint rejects the `UPDATE` with SQLSTATE `23514`. We roll back the whole transaction, *including the transfer row*, and report insufficient funds. Since the key wasn't stored, the client may retry later, when the account has money.
4. **Write the two entries and commit.** Either everything above becomes visible at once, or nothing does.

There's no `SELECT balance` and no `if (balance >= amount)` in Java at all. The constraint is the check, and it can't race.

A few Java details matter here:

- **`setAutoCommit(false)` is what makes it a transaction.** JDBC defaults to autocommit, where every statement commits on its own. Without that line, each statement above would be permanent the moment it ran. Task 2 shows what that does to the books.
- **Always roll back on failure.** After an error, a Postgres transaction refuses further statements. Closing a pooled connection doesn't necessarily roll back for you (HikariCP does roll back uncommitted work on return, but being explicit keeps the intent obvious).
- **Every `?` is a bound parameter,** never string concatenation.
- **try-with-resources returns the connection to the pool.** A code path that forgets to close leaks a pool slot; after 20 leaks every request waits for a connection that never comes.

## The broken version

For comparison, the version most people write first: read, decide in Java, write back.

```java
    // The version most people write first. Every line is a bug under concurrency.
    static Result naiveTransfer(DataSource ds, String key, int from, int to, long amount) throws SQLException {
        try (Connection c = ds.getConnection()) {         // autocommit: each statement commits on its own
            long fromBalance = balance(c, from);
            long toBalance = balance(c, to);
            if (fromBalance < amount) {
                return Result.INSUFFICIENT_FUNDS;
            }
            setBalance(c, from, fromBalance - amount);    // writes back a value that may be stale
            setBalance(c, to, toBalance + amount);
            return Result.OK;
        }
    }

    static long balance(Connection c, int id) throws SQLException {
        try (var ps = c.prepareStatement("SELECT balance FROM accounts WHERE id = ?")) {
            ps.setInt(1, id);
            try (var rs = ps.executeQuery()) {
                rs.next();
                return rs.getLong(1);
            }
        }
    }

    static void setBalance(Connection c, int id, long balance) throws SQLException {
        try (var ps = c.prepareStatement("UPDATE accounts SET balance = ? WHERE id = ?")) {
            ps.setLong(1, balance);
            ps.setInt(2, id);
            ps.executeUpdate();
        }
    }
```

No transaction, no lock, stale balances, no idempotency, no history. It passes every single-user test.

## Testing with 500 concurrent transfers

The test submits 500 transfers on virtual threads, each moving a random amount between two random accounts. Every tenth request is submitted twice with the same key, like a client retry racing the original. The pool has 20 connections, so most of the 550 virtual threads wait for a connection, which is the pool doing its job.

```java
    interface TransferFn {
        Result apply(DataSource ds, String key, int from, int to, long amount) throws SQLException;
    }

    public static void main(String[] args) throws Exception {
        boolean naive = args.length > 0 && args[0].equals("naive");
        TransferFn fn = naive ? Ledger::naiveTransfer : Ledger::transfer;

        var config = new HikariConfig();
        config.setJdbcUrl(System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/ledger"));
        config.setUsername("postgres");
        config.setPassword(System.getenv("PGPASSWORD"));
        config.setMaximumPoolSize(20);

        try (var ds = new HikariDataSource(config);
             var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            var random = new Random();
            var results = new ArrayList<Future<Result>>();
            for (int i = 0; i < 500; i++) {
                int from = 1 + random.nextInt(10);
                int to = 1 + (from + random.nextInt(9)) % 10;           // never equal to from
                long amount = 1 + random.nextInt(50_000);
                String key = UUID.randomUUID().toString();
                int copies = i % 10 == 0 ? 2 : 1;                       // every tenth request is sent twice
                for (int copy = 0; copy < copies; copy++) {
                    results.add(pool.submit(() -> fn.apply(ds, key, from, to, amount)));
                }
            }
            var counts = new EnumMap<Result, Integer>(Result.class);
            for (var f : results) {
                counts.merge(f.get(), 1, Integer::sum);
            }
            System.out.println((naive ? "naive" : "safe") + " requests: " + counts);
            printInvariants(ds);
        }
    }
```

The results of individual transfers depend on timing, so we don't check them. We check **invariants**: facts that must hold after *any* interleaving.

- Total money is unchanged: 10 × 100,000 = 1,000,000 cents.
- No balance is negative.
- Every account's balance equals its starting balance plus the sum of its entries.
- There's at most one transfer per idempotency key.

```java
    static void printInvariants(DataSource ds) throws SQLException {
        try (var c = ds.getConnection(); var st = c.createStatement()) {
            try (var rs = st.executeQuery(
                    "SELECT sum(balance), count(*) FILTER (WHERE balance < 0) FROM accounts")) {
                rs.next();
                System.out.println("total money: " + rs.getLong(1) + " (expected 1000000), negative balances: " + rs.getLong(2));
            }
            try (var rs = st.executeQuery("""
                    SELECT count(*) FROM accounts a
                    WHERE a.balance - 100000 <> COALESCE((SELECT sum(amount) FROM entries e WHERE e.account_id = a.id), 0)""")) {
                rs.next();
                System.out.println("accounts disagreeing with their entries: " + rs.getLong(1));
            }
            try (var rs = st.executeQuery("SELECT count(*), count(DISTINCT idem_key) FROM transfers")) {
                rs.next();
                System.out.println("transfers: " + rs.getLong(1) + ", distinct keys: " + rs.getLong(2));
            }
        }
    }
}
```

Run it, resetting the tables between runs: in psql, `DROP TABLE entries, transfers, accounts;`, then run the schema script above again.

```bash
java -cp "lib/*" Ledger.java
java -cp "lib/*" Ledger.java naive
```

The pool logs a few `INFO` lines at startup; the rest of the output, from three runs of each version on a laptop:

```
safe requests: {OK=390, DUPLICATE=41, INSUFFICIENT_FUNDS=119}
total money: 1000000 (expected 1000000), negative balances: 0
accounts disagreeing with their entries: 0
transfers: 390, distinct keys: 390
```

The other two safe runs reported `OK=399` and `OK=394`, with every invariant holding each time. The naive version:

```
naive requests: {OK=466, INSUFFICIENT_FUNDS=84}
total money: 1020810 (expected 1000000), negative balances: 0
accounts disagreeing with their entries: 10
transfers: 0, distinct keys: 0
```

and in the other two runs, total money of 1,566,851 and 1,887,468. The naive code **created up to 8,874.68 out of nothing**, raised no error, wrote no log line, and left no history to reconstruct what happened. Every request "succeeded". No unit test would catch it; the invariant check catches it on the first run.

Look at the safe numbers too. Fifty keys were sent twice. Forty-one second copies were reported as `DUPLICATE`. The other nine belonged to transfers that failed for insufficient funds: the first attempt rolled back, leaving no key behind, so the copy ran again and failed the same way. That's the intended behavior: a key records a *completed* transfer, not an attempt.

## What goes wrong in real systems

- **Floats for money.** Use integer minor units or `numeric`.
- **Autocommit left on** (the JDBC default), so there's no transaction at all.
- **Updating the two accounts in arbitrary order**: deadlocks under load. And no retry for `40P01`/`40001`: retry those a few times with backoff, never forever.
- **No idempotency key**: the first time a response is lost on a flaky network, a customer is charged twice.
- **Editing or deleting entries.** Auditors expect append-only history; corrections are new transfers.
- **Hot accounts.** A merchant account that receives thousands of transfers a second serializes them all on one row lock. Real systems split such accounts into sub-accounts and sum them, or batch credits.
- **A pool bigger than the database can serve.** 20 connections per instance times 50 instances is 1,000 connections, against Postgres's default `max_connections` of 100.
- **Accounts in two databases.** One local transaction can't cover two databases. [Sagas](info:sagas) and the [payments design](info:payments) take that further.

## Summary

- A double-entry ledger records each transfer as entries that sum to zero, append-only; balances must always equal the sum of entries.
- One transaction per transfer: insert the transfer with a unique idempotency key (`ON CONFLICT DO NOTHING`), apply atomic `balance = balance + ?` updates in a fixed id order, write the entries, commit.
- `CHECK (balance >= 0)` is the overdraft check: race-free, enforced by the database, translated from SQLSTATE `23514`.
- In JDBC, `setAutoCommit(false)` makes it a transaction; always roll back on failure and close connections with try-with-resources.
- Test concurrent code with invariants after many concurrent runs. The naive version passed single-user tests and created money under load without a single error.
