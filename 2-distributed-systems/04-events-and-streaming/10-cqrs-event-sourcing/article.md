deep: true

---

# CQRS and event sourcing

This is a deep dive: it builds on [the transactional outbox](info:outbox) and asks when you'd go further and make events the database itself. You can skip it, and the two stream-processing deep dives after it, and continue with [Shipping behind a flag](info:ship-behind-a-flag).

Two ideas sit behind this article. **Event sourcing** stores the events themselves and derives the current state from them, the way a bank balance is the sum of its transactions. **CQRS** keeps different models for writing data and for reading it. Both are useful, and both are overused. This article builds a small event-sourced account in Java and Postgres, then spends as long on the costs as on the benefits.

## CQRS

**CQRS** (command query responsibility segregation) separates the model used to **change** data from the model used to **read** it. The write side is validated, transactional and normalized. The read side is denormalized and shaped for screens, and may live in a different store: a search index, a cache, a reporting table. Events from the write side update the read side.

A search index or cache fed from your database ([Caching patterns](info:caching-patterns)) is a light version. A full CQRS system accepts that reads are **eventually consistent** with writes, with all of [Read consistency](info:read-consistency)'s "I saved it but don't see it" problems.

It helps when reads and writes have very different shapes or loads, or when you need several differently shaped read models. It hurts for plain CRUD, and for teams and UIs that aren't ready for eventual consistency.

## Event sourcing

**Event sourcing** stores, instead of the current state, the **sequence of events** that led to it. The current state is computed by replaying them. A bank account is the classic example: store `Deposited(100.00)`, `Withdrew(30.00)`, `Deposited(15.00)`; the balance, 85.00, is derived.

What you get:

- **A complete audit log by construction.** Nothing is ever overwritten.
- **Time travel.** "What did we know at 9:00 on Tuesday?" is a replay up to that point.
- **New read models from old history.** Invent a new report next year and build it by replaying everything.
- **Natural integration**: the events can be published to other services.

## A small event-sourced account

Events are facts; commands are requests that may be refused ([The log abstraction](info:log-abstraction)). Two pure functions do the work: `decide` applies business rules to a command and returns new events, and `apply` folds one event into the state. The store only appends.

```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;

public class Account {
    // Events: facts in the past tense
    sealed interface Event permits Deposited, Withdrew {}
    record Deposited(long cents) implements Event {}
    record Withdrew(long cents) implements Event {}

    // Commands: requests that may be refused
    sealed interface Command permits Deposit, Withdraw {}
    record Deposit(long cents) implements Command {}
    record Withdraw(long cents) implements Command {}

    record State(long balance, int version) {}

    // apply: fold one event into the state. Pure, never refuses: the event already happened.
    static State apply(State s, Event e) {
        return switch (e) {
            case Deposited d -> new State(s.balance() + d.cents(), s.version() + 1);
            case Withdrew w -> new State(s.balance() - w.cents(), s.version() + 1);
        };
    }

    // decide: business rules. Returns new events, or refuses.
    static List<Event> decide(State s, Command c) {
        return switch (c) {
            case Deposit d -> List.of(new Deposited(d.cents()));
            case Withdraw w -> {
                if (s.balance() < w.cents()) throw new IllegalStateException("insufficient funds");
                yield List.of(new Withdrew(w.cents()));
            }
        };
    }

    // ---- the event store: append-only, one row per event ----
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    static State load(Connection db, String stream) throws SQLException {
        var q = db.prepareStatement("SELECT type, cents FROM events WHERE stream_id = ? ORDER BY version");
        q.setString(1, stream);
        State s = new State(0, 0);
        try (var rs = q.executeQuery()) {
            while (rs.next()) {
                Event e = rs.getString(1).equals("Deposited") ? new Deposited(rs.getLong(2)) : new Withdrew(rs.getLong(2));
                s = apply(s, e);
            }
        }
        return s;
    }

    // Append at expectedVersion + 1, + 2, ...; the primary key refuses a second writer.
    static void append(Connection db, String stream, int expectedVersion, List<Event> events) throws SQLException {
        var insert = db.prepareStatement("INSERT INTO events (stream_id, version, type, cents) VALUES (?, ?, ?, ?)");
        int v = expectedVersion;
        for (var e : events) {
            insert.setString(1, stream);
            insert.setInt(2, ++v);
            insert.setString(3, e.getClass().getSimpleName());
            insert.setLong(4, switch (e) { case Deposited d -> d.cents(); case Withdrew w -> w.cents(); });
            insert.addBatch();
        }
        insert.executeBatch();
    }

    static String handle(String stream, Command command) {
        try (var db = connect()) {
            State s = load(db, stream);
            List<Event> events = decide(s, command);
            append(db, stream, s.version(), events);
            for (var e : events) s = apply(s, e);
            return "ok, balance now " + s.balance();
        } catch (IllegalStateException e) {
            return "refused: " + e.getMessage();
        } catch (SQLException e) {
            return "conflict: " + e.getSQLState();          // 23505: someone appended first
        }
    }

    public static void main(String[] args) throws Exception {
        try (var db = connect()) {
            db.createStatement().execute("""
                    DROP TABLE IF EXISTS events;
                    CREATE TABLE events (
                        stream_id text   NOT NULL,
                        version   int    NOT NULL,
                        type      text   NOT NULL,
                        cents     bigint NOT NULL,
                        PRIMARY KEY (stream_id, version))""");
            append(db, "account-7", 0, List.of(new Deposited(10_000), new Withdrew(3_000), new Deposited(1_500)));
            System.out.println("account-7: " + load(db, "account-7"));
        }

        // Two withdrawals of 6,000 race; the balance covers only one.
        var start = new CountDownLatch(1);
        var results = new ArrayList<String>();
        var threads = new ArrayList<Thread>();
        for (int i = 0; i < 2; i++) {
            threads.add(Thread.ofVirtual().start(() -> {
                try { start.await(); } catch (InterruptedException e) { return; }
                String r = handle("account-7", new Withdraw(6_000));
                synchronized (results) { results.add(r); }
            }));
        }
        start.countDown();
        for (var t : threads) t.join();
        results.forEach(System.out::println);
        try (var db = connect()) {
            System.out.println("account-7: " + load(db, "account-7"));
        }
    }
}
```

```
account-7: State[balance=8500, version=3]
ok, balance now 2500
conflict: 23505
account-7: State[balance=2500, version=4]
```

Both withdrawals loaded the account at version 3 with 85.00, and both passed the balance check. Both tried to append version 4. The primary key `(stream_id, version)` let exactly one in; the other got a unique violation (`23505`) instead of a lost update that would have taken the balance to -35.00. This **expected-version check** is [optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html) for an append-only store. The loser reloads and runs `decide` again, which now refuses for insufficient funds.

Notice the shape: `decide` enforces rules and returns events; `apply` is a pure function that folds one event into the state; the store appends with a version check.

## The costs people underestimate

- **Schema evolution, forever.** Old events never go away, so every version of every event must stay readable for the life of the system ([Event schemas](info:event-schemas)). You end up writing **upcasters** that translate old events into the current shape as they're loaded.
- **Replay time.** An account with a million events takes a while to load. You add **snapshots**: store the state at version N and replay only what came after.
- **Querying.** "All accounts with a negative balance" can't be answered from the event table; you need a read model, so event sourcing almost always brings CQRS with it.
- **Eventual consistency** between the event store and the read models.
- **Mistakes are permanent.** You can't edit a wrong event; you append a correcting one (`WithdrawalReversed`).
- **Deleting personal data** conflicts with an immutable log. Keep personal data outside the events, or encrypt it per person and delete the key.
- **An unfamiliar model** for the team: debugging by replay and designing aggregates take practice.

```warn header="Kafka is not an event store"
Event sourcing needs "append to this aggregate's stream only if its version is still N". Kafka has no per-key concurrency check: two producers can both append events for account 7, and nothing rejects the second. Kafka is a fine way to **publish** events from an event store; the store itself needs the conditional append, as the Postgres table above has.
```

## The distinction people miss

Using **events for integration** (publishing facts to other services, through the [outbox](info:outbox)) is common and moderate in cost. **Event sourcing**, where the events *are* your database, is a much bigger commitment. Most systems that "want events" want the outbox and a normal database.

Event sourcing is worth considering when most of these are true: the domain needs a strict, meaningful audit trail (ledgers, compliance); you often ask historical questions; you want to derive many views of the same history; the team has the skills and appetite; and you've accepted the costs above. Otherwise, a normal database with an **audit table**, **change data capture** or an **outbox** gives most of the benefit for a fraction of the cost.

## What goes wrong

- **Event sourcing for a CRUD app**, and drowning in upcasters and read models.
- **Events that mirror table rows**, coupling everyone to the storage layout.
- **No snapshots**, so long-lived aggregates load slowly.
- **No plan for versioning events.**
- **Conflating event sourcing with "we use Kafka".**
- **Personal data in immutable events** with no deletion approach.

## Summary

- CQRS separates the write model from one or more read models, at the price of eventual consistency.
- Event sourcing stores events as the source of truth and derives state by replaying them: `decide` produces events, `apply` folds them.
- An expected-version check on append (here, a primary key on stream and version) prevents lost updates between concurrent writers.
- The costs are permanent event versioning, snapshots, read models for querying, corrections by new events, and data deletion.
- Publishing events through an outbox is not event sourcing, and is usually what you need.
