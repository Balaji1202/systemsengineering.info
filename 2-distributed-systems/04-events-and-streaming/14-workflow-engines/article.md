deep: true

---

# Workflow engines and event-triggered runs

This is a deep dive: it builds on [Sagas](info:sagas) and [Choreography and orchestration](info:choreography-orchestration), and looks at the products that run orchestrated workflows for you. Nothing else in the course depends on it.

In [Sagas](info:sagas), the `ROBUST` orchestrator needed a lot of machinery: state persisted before and after every step, retries with idempotency keys, status queries instead of guesses, compensations retried until they succeed, timeouts, and a sweeper for stuck runs. Build that for three workflows and you'll notice you're writing the same framework each time. **Durable workflow engines** (Temporal, AWS Step Functions, Azure Durable Functions, Restate and others) are that framework as a product. This article builds a tiny one in Java to show the core trick, then compares the approach with the outbox and saga code from this chapter.

## The idea: durable execution

A workflow engine lets you write a long-running process as **ordinary code**:

```java
String reservation = ctx.activity("reserve stock", () -> inventory.reserve(orderId));
String payment     = ctx.activity("charge card",   () -> payments.charge(orderId));
ctx.sleep(Duration.ofDays(1));                       // a cooling-off period
ctx.activity("create shipment", () -> shipping.create(orderId, payment, reservation));
```

and promises that it runs to completion even if the process running it crashes, is redeployed, or sleeps for a day. Code with side effects (calls to other services, database writes) goes into **activities**. The engine records every activity's result in a durable **history**. If a worker dies, another worker re-runs the workflow function **from the top**, and each activity that already completed returns its recorded result instead of running again. The code "resumes" without anyone writing resume logic. This is called **replay**.

## A tiny engine

The engine below keeps two tables: `runs` (one row per workflow run) and `history` (one row per completed step, numbered in the order the workflow reached them). `Ctx.activity` looks up the step's number in the history: if it's there, it returns the recorded result; if not, it runs the work and records the result. `Ctx.sleep` is a **durable timer**: it records the wake-up time once, so a restart doesn't reset it.

```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.time.Duration;
import java.time.Instant;
import java.util.function.Supplier;

public class TinyWorkflow {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");

    static class Suspend extends RuntimeException {}       // "come back later": not a failure
    static class Crash extends RuntimeException {}

    // The context a workflow runs in. Every step goes through it, so every step is recorded.
    static class Ctx {
        final Connection db;
        final String runId;
        int seq = 0;

        Ctx(Connection db, String runId) { this.db = db; this.runId = runId; }

        String recorded(int seq) throws SQLException {
            var q = db.prepareStatement("SELECT result FROM history WHERE run_id = ? AND seq = ?");
            q.setString(1, runId);
            q.setInt(2, seq);
            try (var rs = q.executeQuery()) { return rs.next() ? rs.getString(1) : null; }
        }

        void record(int seq, String name, String result) throws SQLException {
            var ins = db.prepareStatement("INSERT INTO history (run_id, seq, name, result) VALUES (?, ?, ?, ?)");
            ins.setString(1, runId);
            ins.setInt(2, seq);
            ins.setString(3, name);
            ins.setString(4, result);
            ins.executeUpdate();
        }

        // Run a step once. On replay, return the recorded result instead of running it again.
        String activity(String name, Supplier<String> work) throws SQLException {
            int s = ++seq;
            String done = recorded(s);
            if (done != null) {
                System.out.println("  replayed  " + name + " -> " + done);
                return done;
            }
            String result = work.get();
            record(s, name, result);
            System.out.println("  executed  " + name + " -> " + result);
            return result;
        }

        // A durable timer: the wake-up time is recorded, so a restart does not reset it.
        void sleep(Duration d) throws SQLException {
            int s = ++seq;
            String due = recorded(s);
            if (due == null) {
                due = Instant.now().plus(d).toString();
                record(s, "timer", due);
            }
            if (Instant.now().isBefore(Instant.parse(due))) {
                System.out.println("  waiting   until " + due);
                throw new Suspend();
            }
        }
    }

    static boolean crashAfterCharge = true;

    // The workflow: ordinary code, but every side effect goes through ctx.
    static void orderWorkflow(Ctx ctx, String orderId) throws SQLException {
        String reservation = ctx.activity("reserve stock", () -> "res-" + orderId);
        String payment = ctx.activity("charge card", () -> "pay-" + orderId);
        if (crashAfterCharge) { crashAfterCharge = false; throw new Crash(); }
        ctx.sleep(Duration.ofSeconds(2));                    // e.g. a cooling-off period
        ctx.activity("create shipment", () -> "ship-" + orderId + " for " + payment + ", " + reservation);
    }

    // A worker picks up a run and executes it from the top, replaying recorded steps.
    static void work(Connection db, String runId) throws SQLException {
        System.out.println("worker runs " + runId);
        try {
            orderWorkflow(new Ctx(db, runId), runId.substring("order-".length()));
            var done = db.prepareStatement("UPDATE runs SET status = 'completed' WHERE id = ?");
            done.setString(1, runId);
            done.executeUpdate();
            System.out.println("  completed");
        } catch (Suspend s) {
            // a timer sweep would call work() again when the timer is due
        } catch (Crash c) {
            System.out.println("  CRASH");
        }
    }

    // Starting a run is idempotent: the run id comes from the triggering event.
    static void start(Connection db, String runId) throws SQLException {
        var ins = db.prepareStatement("INSERT INTO runs (id, status) VALUES (?, 'running') ON CONFLICT DO NOTHING");
        ins.setString(1, runId);
        System.out.println("start " + runId + ": " + (ins.executeUpdate() == 1 ? "new run" : "already exists"));
    }

    public static void main(String[] args) throws Exception {
        try (Connection db = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            db.createStatement().execute("""
                    DROP TABLE IF EXISTS runs, history;
                    CREATE TABLE runs (id text PRIMARY KEY, status text NOT NULL);
                    CREATE TABLE history (run_id text, seq int, name text NOT NULL, result text NOT NULL,
                                          PRIMARY KEY (run_id, seq));""");
            start(db, "order-4821");
            start(db, "order-4821");          // the same OrderPlaced event delivered twice
            work(db, "order-4821");           // crashes after charging
            work(db, "order-4821");           // a restarted worker: replays, then waits on the timer
            Thread.sleep(2500);
            work(db, "order-4821");           // the timer is due: replays, then finishes
        }
    }
}
```

```
start order-4821: new run
start order-4821: already exists
worker runs order-4821
  executed  reserve stock -> res-4821
  executed  charge card -> pay-4821
  CRASH
worker runs order-4821
  replayed  reserve stock -> res-4821
  replayed  charge card -> pay-4821
  waiting   until 2026-12-30T04:46:22.301441Z
worker runs order-4821
  replayed  reserve stock -> res-4821
  replayed  charge card -> pay-4821
  executed  create shipment -> ship-4821 for pay-4821, res-4821
  completed
```

Read it top to bottom:

- **Starting is idempotent.** The run id comes from the triggering event, `order-4821`. The same `OrderPlaced` delivered twice tries to start the same run twice; the primary key makes the second a no-op. That's [delivery semantics](info:delivery-semantics) applied to workflow starts.
- **The crash after charging** lost nothing. The next worker replayed `reserve stock` and `charge card` from history, without calling inventory or payments again, and carried on.
- **The timer survived** the restart. The second worker found the recorded wake-up time, saw it hadn't passed, and suspended. A real engine has a timer service that schedules the run again when the timer is due; here, `main` simply waits and calls `work` again.
- **Results flow across restarts.** `create shipment` uses `payment` and `reservation`, which came from history, not from memory that died with the first worker.

## What replay demands of your code

Replay only works if the workflow function makes **the same decisions in the same order** every time it runs. So, inside workflow code:

- **No direct side effects.** Every call to the outside world goes through an activity. A `System.out.println` in the workflow body prints again on every replay; a direct HTTP call would be made again.
- **No non-determinism.** `Instant.now()`, `Math.random()`, `UUID.randomUUID()`, iterating a `HashMap`, reading a config file that may have changed: any of these can make a replay take a different branch, so the step numbers no longer match the history. Real engines give you deterministic replacements (`workflow time`, seeded random, side-effect recording) and detect mismatches.
- **Versioning.** A run started last week replays with the code you deploy today. If you reorder or insert activities, old runs' histories no longer match. Engines provide versioning markers so a workflow can branch on which version a run started with; without them, you'd wait for all old runs to finish before changing the code.
- **Activities must still be idempotent.** The engine records an activity's result **after** it returns. A worker that dies between the activity's effect and the recording will run the activity again. Same idempotency keys as in [Sagas](info:sagas): the workflow id plus the step.

```warn header="The engine's guarantee ends at the activity boundary"
Durable execution makes the **workflow** exactly-once in effect. Each **activity** is still at-least-once. Charging a card twice is prevented by the payment provider honoring your idempotency key, not by the engine.
```

## Timers, signals and queries

Three more features turn this into something you'd run in production:

- **Durable timers.** "Wait 24 hours, then send a reminder" or "if payment hasn't arrived in 15 minutes, cancel" are one line of workflow code. The engine stores the timer and wakes the run when it's due, even if no worker was running in between. This replaces the sweeper jobs and `due_at` columns you'd otherwise write.
- **Signals.** External events delivered to a running workflow: "the customer approved the quote", "the courier picked up the parcel". The workflow waits for a signal like it waits for a timer, often with a timeout ("wait up to 3 days for approval"). Signals are recorded in the history, so replay sees them in the same order.
- **Queries.** Read a running workflow's current state ("awaiting approval since Tuesday") without changing it, which is exactly the visibility choreography lacks.

## Starting runs from events, webhooks and schedules

Workflows rarely start from a user clicking a button directly. Common triggers:

- **A Kafka event.** A small consumer reads `order.placed` and starts a run with the workflow id derived from the event (`order-<id>`). If the consumer crashes and the event is delivered again, the engine rejects or ignores the duplicate start because a run with that id exists. The consumer commits its offset only after the start is acknowledged.
- **A webhook.** A payment provider calls your endpoint. The handler verifies the signature, then either starts a workflow or **signals** an existing one (`payment-confirmed` to `order-4821`), and returns quickly. Using the provider's event id in the workflow or signal id makes the provider's retries harmless.
- **A schedule.** "Every night at 02:00, reconcile yesterday's payments." Engines have cron-like schedules that start a run with an id that includes the scheduled time, so a schedule firing twice can't start two runs for the same night.

In every case the trigger is at-least-once, and the **workflow id is the idempotency key** that makes it effectively-once.

## Engine or outbox and saga?

| | Outbox, consumers and hand-written saga | Durable workflow engine |
|---|---|---|
| Moving parts | Your database, Kafka, your code | An engine cluster (or a managed service) plus workers |
| Where the process lives | Spread across state tables, topics and consumers | One function, with its history |
| Timers and timeouts | Sweeper jobs and `due_at` columns | Built in |
| Visibility | Whatever you build | A UI and queries per run |
| Code constraints | None beyond idempotency | Determinism and versioning rules |
| Fan-out to many independent consumers | Natural (topics, consumer groups) | Not its job |
| Throughput for simple event streams | Very high | Lower; each step is persisted by the engine |

A reasonable rule: use **topics and consumers** for high-volume streams and fan-out ([Choreography and orchestration](info:choreography-orchestration)); use a **workflow engine** for long-running, multi-step processes with timers, human waits and compensations; and connect them with events. The outbox still has a job in that world: the service that owns an order publishes `OrderPlaced` reliably, and the consumer that starts the workflow reads it.

## Agent runs are workflows

Long-running AI agents have the same shape: many steps, each calling a model or a tool, some waiting for a human, all of which must survive crashes without repeating side effects. aiengineering.info covers the agent side in [Long-running tasks](https://balaji1202.github.io/aiengineering.info/long-running-tasks.html) and [Resume](https://balaji1202.github.io/aiengineering.info/resume.html). Everything in this article applies: model calls and tool calls are activities, their results are recorded so a resumed run doesn't pay for them twice, approvals are signals, and the run id is the idempotency key.

## What goes wrong

- **Side effects in workflow code** instead of activities, repeated on every replay.
- **Non-deterministic workflow code** (`now()`, random, unordered maps), breaking replay in ways that show up weeks later.
- **Changing workflow code without versioning** while old runs are still in flight.
- **Assuming activities are exactly-once.**
- **Random workflow ids**, so a redelivered trigger starts a second run.
- **Putting a high-volume event stream through a workflow engine** that a plain consumer would handle.

## Summary

- A durable workflow engine runs ordinary-looking code to completion across crashes by recording each activity's result and replaying the function from the top.
- Workflow code must be deterministic and side-effect free; activities do the work and must be idempotent.
- Durable timers, signals and queries replace sweeper jobs, polling and hand-built status pages.
- Runs started from events, webhooks or schedules use the workflow id as the idempotency key.
- Use topics and consumers for streams and fan-out, an engine for long multi-step processes, and events to connect them.
