# Crash safety

Reviewers of database code ask one question more than any other: *what if the server dies in the middle?* For the ledger from the [previous article](info:ledger) we can answer that with evidence instead of confidence. We'll kill the database while it's under load, start it again, and check the books.

## What we expect

From [How Postgres stores data](info:postgres-storage): a commit is acknowledged only after its WAL records are flushed to disk, and on restart Postgres replays the WAL. So after a crash we expect:

- every transfer the database **acknowledged** as committed is still there;
- no transfer is **half there**: a transfer row without its entries, or a debit without its credit;
- the invariants from the ledger hold: total money unchanged, no negative balance, every balance equal to its entries.

Note what isn't on the list: transfers that were in flight. Those may or may not have committed, and the client can't always tell which. Hold on to that thought.

## A load test that remembers what it was told

To check the first expectation, the client must record which transfers the database confirmed. `CrashTest.java` sits next to `Ledger.java` and calls its `transfer` method (Java compiles the other file in the same folder on demand). With `load`, 50 virtual threads send transfers for a number of seconds and write every acknowledged idempotency key to a file. With `check`, it counts how many of those keys made it into the database and prints the ledger's invariants:

```java
import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;

import java.nio.file.*;
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

// Uses Ledger.java from the same directory (Java 22+ compiles it on demand).
public class CrashTest {

    static HikariDataSource pool() {
        var config = new HikariConfig();
        config.setJdbcUrl(System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/ledger"));
        config.setUsername("postgres");
        config.setPassword(System.getenv("PGPASSWORD"));
        config.setMaximumPoolSize(20);
        config.setConnectionTimeout(2_000);
        config.setInitializationFailTimeout(-1);     // start even if the database is down
        return new HikariDataSource(config);
    }

    // Sends transfers for `seconds` and records every key the database acknowledged.
    static void load(int seconds) throws Exception {
        var acknowledged = ConcurrentHashMap.<String>newKeySet();
        var errors = new AtomicInteger();
        long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds);
        try (var ds = pool(); var exec = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int worker = 0; worker < 50; worker++) {
                exec.submit(() -> {
                    var random = ThreadLocalRandom.current();
                    while (System.nanoTime() < end) {
                        int from = 1 + random.nextInt(10);
                        int to = 1 + (from + random.nextInt(9)) % 10;
                        String key = UUID.randomUUID().toString();
                        try {
                            if (Ledger.transfer(ds, key, from, to, 1 + random.nextInt(50_000)) == Ledger.Result.OK) {
                                acknowledged.add(key);
                            }
                        } catch (SQLException e) {
                            errors.incrementAndGet();        // database down or restarting
                            Thread.sleep(100);
                        }
                    }
                    return null;
                });
            }
        }
        Files.write(Path.of("acknowledged.txt"), acknowledged);
        System.out.println("acknowledged transfers: " + acknowledged.size() + ", failed requests: " + errors);
    }

    // After the restart: every acknowledged key must be in the database, and the books must balance.
    static void check() throws Exception {
        var acknowledged = Files.readAllLines(Path.of("acknowledged.txt"));
        try (var ds = pool(); var c = ds.getConnection();
             var ps = c.prepareStatement("SELECT count(*) FROM transfers WHERE idem_key = ANY (?)")) {
            ps.setArray(1, c.createArrayOf("text", acknowledged.toArray()));
            try (var rs = ps.executeQuery()) {
                rs.next();
                System.out.println("acknowledged: " + acknowledged.size() + ", found after restart: " + rs.getLong(1));
            }
            Ledger.printInvariants(ds);
        }
    }

    public static void main(String[] args) throws Exception {
        System.setProperty("org.slf4j.simpleLogger.defaultLogLevel", "error");   // quiet the pool's logs
        if (args[0].equals("load")) load(Integer.parseInt(args[1]));
        else check();
    }
}
```

## Pull the plug

Reset the ledger tables as in [the ledger](info:ledger), then use two terminals. In the first, start eight seconds of load:

```bash
java -cp "lib/*" CrashTest.java load 8
```

In the second, about four seconds later, kill the database and start it again:

```bash
docker kill se-postgres && sleep 1 && docker start se-postgres
```

`docker kill` sends `SIGKILL` to every process in the container: no shutdown, no flushing, no cleanup. The data volume survives, so `docker start` brings up the same database. Watch it recover in the server's log. The log also holds one error line per transfer refused for insufficient funds, so filter it: `docker logs se-postgres 2>&1 | grep -A8 'was interrupted'`. If the container has crashed before, the last match is this crash. Timestamps trimmed:

```
LOG:  database system was interrupted; last known up at 2026-12-30 04:14:39 UTC
LOG:  database system was not properly shut down; automatic recovery in progress
LOG:  redo starts at 0/1773F90
FATAL:  the database system is not yet accepting connections
DETAIL:  Consistent recovery state has not been yet reached.
LOG:  invalid record length at 0/23D77B0: expected at least 24, got 0
LOG:  redo done at 0/23D7788 system usage: CPU: user: 0.03 s, system: 0.00 s, elapsed: 0.03 s
LOG:  checkpoint starting: end-of-recovery immediate wait
LOG:  database system is ready to accept connections
```

Read it as a story. Postgres notices it wasn't shut down properly. It starts replaying the WAL ("redo") from the last checkpoint's position, `0/1773F90`, refusing connections until it's consistent (that `FATAL` is one of our load-test threads knocking too early). At `0/23D77B0` it finds the end of the valid log, an incomplete record that was being written when the process died, and stops there: everything before it is replayed, everything after it never happened. It writes a checkpoint so the next crash won't need this replay, and opens for business. Recovery took 30 milliseconds, because there were only about 12 MB of WAL since the last checkpoint.

Meanwhile the load test saw connection errors for a second or two, then carried on. When it finishes:

```
acknowledged transfers: 4501, failed requests: 80
```

Now check:

```bash
java -cp "lib/*" CrashTest.java check
```

```
acknowledged: 4501, found after restart: 4501
total money: 1000000 (expected 1000000), negative balances: 0
accounts disagreeing with their entries: 0
transfers: 4502, distinct keys: 4502
```

Every acknowledged transfer survived. Money is conserved, no balance is negative, every balance matches its entries: no transfer is half-applied. Transfers that were in flight at the moment of the crash simply don't exist. That's **atomicity** and **durability**, observed rather than recited.

## The transfer nobody heard about

Look again: 4,501 acknowledged, but **4,502** transfers in the database. One transfer committed, and the crash happened before the "committed" reply reached the client. To the client it was just another connection error.

This isn't a Postgres quirk; it's unavoidable in any system where a reply travels over a network. A client that sees an error after sending a request **can't know** whether the request took effect. If it gives up, a payment that went through looks failed to the user. If it retries *without* an idempotency key, a payment that went through happens twice. With the key, the retry is safe: if the first attempt committed, the retry finds the key and does nothing; if it didn't, the retry does the work. That one extra row is why the ledger has idempotency keys.

## Weaken durability on purpose

What does `synchronous_commit = off` from [the first article](info:postgres-storage) do in practice? Turn it off, repeat the experiment, and turn it back on afterwards:

```bash
docker exec -it se-postgres psql -U postgres -c "ALTER SYSTEM SET synchronous_commit = off" -c "SELECT pg_reload_conf()"
# reset the tables, run the load, kill and restart, check
docker exec -it se-postgres psql -U postgres -c "ALTER SYSTEM RESET synchronous_commit" -c "SELECT pg_reload_conf()"
```

Two typical runs:

```
acknowledged: 8168, found after restart: 8143
total money: 1000000 (expected 1000000), negative balances: 0
accounts disagreeing with their entries: 0
```

```
acknowledged: 5393, found after restart: 5376
```

The load test got more done in the same time, since commits no longer waited for the flush. But 25 and 17 transfers that the database had **confirmed** were gone after the restart. The invariants still hold: each lost transfer is lost completely, so the database is consistent, just missing the last fraction of a second of history. For page-view counters that may be fine. For money, a customer was told "paid" and the record vanished.

```smart header="A process crash isn't a power cut"
`docker kill` kills Postgres, but the operating system keeps running, and so does its page cache. Data that Postgres had written to the OS but not yet flushed to the physical disk survives a process crash. That's why `synchronous_commit = off` lost data here (the WAL was still in Postgres's own memory) but `fsync = off` would *not* visibly lose anything in this experiment. To test `fsync` you'd have to crash the machine itself: a VM power-off, a pulled cable. Real outages include both kinds, plus disks that lie about having flushed. Durability claims are only as good as the crash you tested.
```

## Questions to answer before production

A reviewer of the ledger will ask these. Each answer should point at a mechanism, not a hope.

- **What are your invariants, and how do you know they hold?** Total money, no negative balances, balances equal to entries, one transfer per key, checked after concurrent load and after a crash. In production, a scheduled reconciliation job recomputes balances from entries and alerts on any difference.
- **What if the server dies after the transfer row is inserted but before the entries?** Everything is one transaction, so none of it survives. You just watched it.
- **What if the client times out and retries?** The idempotency key makes the retry safe.
- **What's the scaling bottleneck?** A hot account: every transfer touching it queues on its row lock. Sub-accounts, or batching credits, spread the load.
- **What if the accounts live in two databases?** One local transaction can't span them. You'd need a [saga](info:sagas) of local transactions with compensations, or two-phase commit.
- **What would you monitor?** Transfer rate, errors by kind (insufficient funds, deadlocks, serialization failures), p99 latency, lock waits, the age of the oldest open transaction, and the reconciliation job's result.

## Summary

- Test durability by crashing the database under load (`docker kill`) and checking invariants afterwards, not by reading documentation.
- After a crash, Postgres replays the WAL from the last checkpoint up to the last complete record: every acknowledged commit survives, and in-flight transactions vanish entirely.
- A client can't know whether a request that failed with a connection error was committed; one transfer in the test committed without its acknowledgment arriving. Idempotency keys make retries safe in exactly this case.
- With `synchronous_commit = off`, acknowledged commits from the last moments before a crash were lost (25 of 8,168 in one run), though the database stayed consistent.
- A process crash and a power loss test different things; `fsync` only matters for the second.
