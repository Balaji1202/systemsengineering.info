# Reliability patterns

Many HTTP client libraries retry a failed read a few times, waiting longer each time: about 1 second, then 2, then 4. That's **retry with exponential backoff**. Many of them don't retry writes by default, and that's deliberate. Retrying "create order" without protection can create two orders.

This article is about making retries safe, and about the ways retries destroy a system that's already struggling. The starting assumption of reliable engineering is that **every call can fail, be slow, or happen twice.** Networks drop packets, servers restart in the middle of work, and, as [message queues](info:message-queues) showed, brokers deliver messages more than once on purpose. Three tools make that survivable: idempotency, careful retries, and dead letters.

## Idempotency

An operation is **idempotent** if doing it twice has the same effect as doing it once. `SET balance = 100` is idempotent; `balance = balance + 10` isn't. `PUT /orders/42/address` and `DELETE /orders/42` can be idempotent; `POST /orders` normally isn't.

To make a non-idempotent operation safe to repeat, the client sends an **idempotency key**: a unique id for the user's intent. The server remembers the keys it has processed. A second request with the same key returns the original result and does nothing else. Payment APIs work this way: Stripe, for example, takes the key in an `Idempotency-Key` header.

A unique constraint in PostgreSQL does the remembering. Here's a charge recorded at most once per key, in the `shop` database:

```java
import java.sql.*;
import java.util.UUID;
import java.util.concurrent.Executors;

public class Charges {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");

    record Charge(long id, String orderId, long amountCents, boolean replayed) {}

    // Record a charge at most once per idempotency key
    static Charge charge(Connection db, String key, String orderId, long amountCents) throws SQLException {
        try (var insert = db.prepareStatement("""
                INSERT INTO charges (idempotency_key, order_id, amount_cents) VALUES (?, ?, ?)
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id""")) {
            insert.setString(1, key);
            insert.setString(2, orderId);
            insert.setLong(3, amountCents);
            try (var rs = insert.executeQuery()) {
                if (rs.next()) return new Charge(rs.getLong(1), orderId, amountCents, false);   // first time
            }
        }
        try (var select = db.prepareStatement(
                "SELECT id, order_id, amount_cents FROM charges WHERE idempotency_key = ?")) {
            select.setString(1, key);
            try (var rs = select.executeQuery()) {
                rs.next();
                if (!rs.getString(2).equals(orderId) || rs.getLong(3) != amountCents) {
                    throw new IllegalArgumentException("key reused for a different request");  // answer 422
                }
                return new Charge(rs.getLong(1), orderId, amountCents, true);               // a repeat
            }
        }
    }

    public static void main(String[] args) throws Exception {
        try (var db = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            db.createStatement().execute("""
                DROP TABLE IF EXISTS charges;
                CREATE TABLE charges (
                    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    idempotency_key text   NOT NULL UNIQUE,
                    order_id        text   NOT NULL,
                    amount_cents    bigint NOT NULL,
                    created_at      timestamptz NOT NULL DEFAULT now())""");

            // The key is created once, when the user presses "Pay", and reused by every retry
            String key = UUID.randomUUID().toString();
            System.out.println(charge(db, key, "A-1001", 4999));
            System.out.println(charge(db, key, "A-1001", 4999));      // the client timed out and retried

            // The bug: a fresh key per attempt protects nothing
            System.out.println(charge(db, UUID.randomUUID().toString(), "A-1002", 1500));
            System.out.println(charge(db, UUID.randomUUID().toString(), "A-1002", 1500));

            // Twenty concurrent retries with one key
            String key3 = UUID.randomUUID().toString();
            try (var ex = Executors.newVirtualThreadPerTaskExecutor()) {
                for (int i = 0; i < 20; i++) {
                    ex.submit(() -> {
                        try (var c = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
                            return charge(c, key3, "A-1003", 2500);
                        }
                    });
                }
            }
            try (var rs = db.createStatement().executeQuery(
                    "SELECT order_id, count(*) FROM charges GROUP BY order_id ORDER BY order_id")) {
                while (rs.next()) System.out.println(rs.getString(1) + " rows: " + rs.getInt(2));
            }
        }
    }
}
```

```
Charge[id=1, orderId=A-1001, amountCents=4999, replayed=false]
Charge[id=1, orderId=A-1001, amountCents=4999, replayed=true]
Charge[id=3, orderId=A-1002, amountCents=1500, replayed=false]
Charge[id=4, orderId=A-1002, amountCents=1500, replayed=false]
A-1001 rows: 1
A-1002 rows: 2
A-1003 rows: 1
```

Read it line by line:

- The retry of `A-1001` got back the original charge, `id=1`, marked as a replay. One row.
- `A-1002` was charged twice, because each attempt made a new key. The key must be created **at the start of the user's intent** (when the payment form opens, or when the button is pressed) and reused by every retry of that intent. A key generated per attempt protects nothing.
- Twenty concurrent requests with one key produced one row. When two transactions insert the same key at once, PostgreSQL makes the second wait until the first commits, and then `ON CONFLICT DO NOTHING` skips it. The unique index does the coordination; [locks and deadlocks](info:locks-deadlocks) explains the waiting.
- The ids jumped from 1 to 3: the conflicting insert used up identity value 2. Sequences never go back, so gaps are normal and mean nothing.

The check that the stored request matches the new one matters too. A client bug that reuses a key for a *different* charge should get an error (`422 Unprocessable Content`), not someone else's result.

In a real payment flow the effect is a call to a payment provider, not just a row. Then you insert the key first with a status of `pending`, call the provider (passing your key on, if it accepts one), and record the result. A retry that finds `pending` waits or reports "in progress" instead of charging again. The same idea makes an AI agent's tool calls safe to retry; [idempotent tool calls](https://balaji1202.github.io/aiengineering.info/idempotency.html) covers that side.

The same unique-constraint trick protects queue consumers, with the message or job id as the key:

```sql
INSERT INTO effects (job_id) VALUES ($1) ON CONFLICT DO NOTHING;   -- at most once per job
```

## Retries, done carefully

**Retry only what can succeed next time.** Timeouts, connection resets, `502`, `503` and `504` are worth retrying. `400`, `401`, `403`, `404` and `422` aren't: the same request gets the same answer. `429 Too Many Requests` means retry, but only after the delay in its `Retry-After` header.

**Retry only what's safe to repeat.** `GET` is safe. A `POST` is safe only with an idempotency key.

**Back off.** Wait before retrying, and wait longer each time: 100 ms, 200 ms, 400 ms, 800 ms. That's **exponential backoff**, up to a cap.

**Add jitter.** Make each wait random. This is the step people skip, and it matters enormously, as the next section shows.

**Cap everything.** Limit the number of attempts and the total time. Never retry forever.

Spring has annotations for all of this, covered in [Resilience](https://balaji1202.github.io/java.info/resilience.html). Here we look at why the rules are what they are, and the first task has you write the retry loop yourself.

## Why jitter matters: a simulation

Suppose a server that can handle 100 requests per second comes back after an outage, and 2,000 clients are waiting to retry. What the clients do next decides whether it recovers or is knocked over again.

This program is a **simulation**, not a measurement of real servers. Time moves in 100 ms ticks. In each tick, the server serves up to 10 of the requests that arrive, chosen at random, and rejects the rest; each rejected client schedules its next attempt according to its strategy, with backoff capped at 12.8 seconds:

```java
import java.util.ArrayList;
import java.util.Collections;
import java.util.Random;

// A simulation, not a benchmark: time moves in 100 ms ticks and no network is involved.
public class RetrySim {
    enum Strategy { FIXED, EXPONENTIAL, FULL_JITTER }

    public static void main(String[] args) {
        for (Strategy s : Strategy.values()) simulate(s, 2000, 100, 7);
    }

    static void simulate(Strategy strategy, int clients, int capacityPerSecond, long seed) {
        var random = new Random(seed);
        int perTick = capacityPerSecond / 10;              // the server can answer this many per 100 ms tick
        int[] nextTry = new int[clients];                  // tick at which each client tries next
        int[] attempts = new int[clients];
        boolean[] done = new boolean[clients];
        int left = clients, tick = 0, maxTicks = 60_000;   // give up after 6,000 simulated seconds
        long total = 0;
        int worstBurst = 0;

        while (left > 0 && tick < maxTicks) {
            var due = new ArrayList<Integer>();
            for (int i = 0; i < clients; i++) if (!done[i] && nextTry[i] <= tick) due.add(i);
            if (tick > 0) worstBurst = Math.max(worstBurst, due.size());
            total += due.size();
            Collections.shuffle(due, random);              // the server serves a random subset

            for (int k = 0; k < due.size(); k++) {
                int i = due.get(k);
                if (k < perTick) { done[i] = true; left--; continue; }   // served
                attempts[i]++;                                            // rejected: schedule a retry
                int backoff = 10 * (1 << Math.min(attempts[i], 7));      // 200 ms, 400 ms, ... capped at 12.8 s
                nextTry[i] = tick + switch (strategy) {
                    case FIXED -> 10;                                     // always 1 second
                    case EXPONENTIAL -> backoff;
                    case FULL_JITTER -> 1 + random.nextInt(backoff);      // uniform in [1, backoff]
                };
            }
            tick++;
        }
        System.out.printf("%-12s %s  requests=%,d  worst 100 ms burst=%,d%n", strategy,
                left == 0 ? String.format("all done after %.1f s", tick / 10.0)
                          : String.format("%d still failing after %.0f s", left, tick / 10.0),
                total, worstBurst);
    }
}
```

```
FIXED        all done after 199.1 s  requests=201,000  worst 100 ms burst=1,990
EXPONENTIAL  1480 still failing after 6000 s  requests=90,740  worst 100 ms burst=1,990
FULL_JITTER  all done after 66.0 s  requests=8,462  worst 100 ms burst=154
```

The ideal is 2,000 requests, one success per client, taking 20 seconds at 100 per second. Read the results slowly:

- **Retrying every second** got everyone through eventually, but sent 100 times more requests than necessary. The retries *are* the overload.
- **Exponential backoff without jitter** is worse than it looks. The clients failed together, waited exactly the same time, and came back together, again and again. The server only ever saw synchronized waves of nearly 2,000 requests, served 10 of each, and after 6,000 simulated seconds three quarters of the clients still hadn't succeeded. Backoff without jitter keeps clients in **lockstep**.
- **Full jitter** spread the retries out. The load settled near the server's capacity (the worst burst was 154 requests in 100 ms, against 1,990), and everyone finished in about a minute.

The exact numbers depend on the seed and the assumptions; the shape of the result doesn't. Change the capacity or the number of clients and try it.

**Full jitter** means: pick the wait uniformly between zero and the backoff ceiling for this attempt.

```java
long ceiling = Math.min(capMs, baseMs << attempt);         // 100, 200, 400, ... up to the cap
long sleep = ThreadLocalRandom.current().nextLong(ceiling + 1);
```

## Retry storms

The simulation shows a **retry storm**, which is behind many real outages. A dependency slows down; every client times out and retries; the extra load slows it down further; a small problem becomes a large one. Jitter helps. So do these:

- **A retry budget.** Allow retries to be at most, say, 10% of normal traffic. When the budget is spent, fail instead of retrying.
- **Circuit breakers.** After repeated failures, stop calling the dependency for a while and fail fast. [Surviving a Redis outage](info:redis-outage) builds one.
- **Deadlines.** Pass the caller's remaining time along with each call, so nobody keeps working (or retrying) on a request that the user has already given up on.
- **Retry at one layer.** If the browser retries 3 times, the gateway 3 times and the service 3 times, one click can become 27 calls. The third task counts this.

## Dead letters for work that can't succeed

Retries fix temporary failures. A **permanent** failure (a malformed payload, a bug that one input triggers) fails every time, so retrying it wastes capacity forever. After a fixed number of attempts, move the work aside: to a dead-letter queue, as in [message queues](info:message-queues), or to a `dead` status in a jobs table. Record the error with it, and alert someone.

## A worker's life

Put the three tools together and a well-behaved background worker follows this loop:

1. Claim a job and count the attempt.
2. Do the work idempotently, keyed by the job id.
3. On success, mark the job done.
4. On a temporary failure, schedule a retry at `now + random(0, backoff(attempt))`.
5. After the maximum number of attempts, mark the job dead, with the error.
6. If the worker itself dies, a **lease** (a time limit on its claim) expires and another worker takes the job.

The hardest case is a worker that does the work and then dies before recording success. The job will run again, and the effect mustn't happen twice. That's what the unique constraint on the effect is for. [A reliable job worker](info:job-worker) builds this loop on PostgreSQL and attacks it with crashes, poison jobs and shutdowns.

## What goes wrong in real systems

- **Retrying non-idempotent writes**, and charging customers twice.
- **Idempotency keys generated per attempt**, or expired before the client's last retry.
- **Retrying without backoff or jitter**, turning a blip into an outage.
- **Retrying at every layer**, multiplying one failure into dozens of calls.
- **Retrying permanent errors**, which wastes capacity and hides the bug.
- **No visibility.** Without alerts on retry rates and dead letters, failures stay invisible until a customer complains.

## Summary

- Assume every call can fail, be slow, or happen twice.
- Make writes idempotent with a key created at the start of the user's intent, stored under a unique constraint. Repeats return the original result.
- Retry only temporary errors, only safe operations, with exponential backoff, a cap on attempts and a total time limit.
- Always add jitter. In the simulation, backoff without jitter kept 2,000 clients in lockstep for well over an hour of simulated time; full jitter got them all through in about a minute.
- Prevent retry storms with retry budgets, circuit breakers, deadlines, and retries at a single layer.
- After a few attempts, send permanent failures to a dead letter with the reason, and alert on it.
