# Workers, leases and fencing tokens

Long-lived connections often send **heartbeat** messages so each side can tell the other is still there: silence means the peer is probably gone. Login sessions and access tokens have an **expiry**, and stay valid only if they're renewed in time. Both ideas come together in this article.

In a distributed system you can never be sure a machine has died, only that you haven't heard from it lately. So work is handed out for a limited time, a **lease**, and the holder keeps renewing it. If the renewals stop, the lease expires and the work goes to someone else.

This article also contains one of the most important ideas in distributed systems, and it's subtle: **a worker that has lost its lease may not know it.**

We're building the worker process from [the RFC](info:capstone-rfc). It reads the `jobs` table that [the ingestion API](info:ingestion-api) fills.

## The worker's shape

`Worker.java` runs a fixed number of **slots**. Each slot is a virtual thread in a loop: claim a job, run it, record the outcome, repeat. When there's nothing to do, it sleeps for a short, jittered interval, so many idle workers don't poll in lockstep:

```java
static final String NAME = env("WORKER_NAME", "worker-" + UUID.randomUUID().toString().substring(0, 8));
static final double LEASE_SECONDS = Double.parseDouble(env("LEASE_SECONDS", "10"));
static final int SLOTS = Integer.parseInt(env("SLOTS", "4"));
static final AtomicBoolean stopping = new AtomicBoolean();

record Job(long id, String kind, JsonNode payload, int attempt, int maxAttempts) {}

static void slotLoop() {
    while (!stopping.get()) {
        try {
            Job job = claim();
            if (job == null) {
                Thread.sleep(200 + ThreadLocalRandom.current().nextInt(200));   // idle: poll with jitter
            } else {
                run(job);
            }
        } catch (InterruptedException e) {
            return;
        } catch (Exception e) {
            Log.error("slot error", "worker", NAME, "error", e.toString());
            sleepQuietly(1000);
        }
    }
}
```

`main` starts `SLOTS` of these and registers a shutdown hook that sets `stopping` and joins the slot threads: on `SIGTERM` a worker stops claiming but **finishes the jobs it holds**, the same graceful shutdown as the API's. `Db.java` and `Log.java` are shared with the API. Here is the frame of `Worker.java`; the fields and `slotLoop` above, and the methods in the rest of this article, go inside the class:

```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.zaxxer.hikari.HikariDataSource;
import java.io.IOException;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.UUID;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

public class Worker {
    static final ObjectMapper JSON = new ObjectMapper();
    static HikariDataSource pool;

    public static void main(String[] args) throws InterruptedException {
        pool = Db.pool("worker");
        var slots = new ArrayList<Thread>();
        for (int i = 0; i < SLOTS; i++) {
            slots.add(Thread.ofVirtual().start(Worker::slotLoop));
        }
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            Log.info("worker draining", "worker", NAME);
            stopping.set(true);                       // slots stop claiming new jobs
            for (Thread t : slots) {
                try { t.join(); } catch (InterruptedException e) { return; }
            }
            pool.close();
            Log.info("worker stopped cleanly", "worker", NAME);
        }));
        Log.info("worker started", "worker", NAME, "slots", SLOTS, "lease_s", LEASE_SECONDS);
        for (Thread t : slots) t.join();              // virtual threads don't keep the JVM alive; main must wait
    }

    static String env(String name, String fallback) {
        return System.getenv().getOrDefault(name, fallback);
    }

    static void sleepQuietly(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }

    // ... the fields, slotLoop, and the methods below ...
}
```

Every worker needs a name that's unique across the whole fleet, because the name goes into the database as the lease owner. A random suffix guarantees that. (A process id doesn't: in [containers](info:containerize) every worker is process 1.)

## Claiming a job with a lease

[A reliable job worker](info:job-worker) introduced `FOR UPDATE SKIP LOCKED`: many workers can each grab a different row without waiting for each other. Here the claim also takes a lease:

```java
static Job claim() throws SQLException, IOException {
    try (var c = pool.getConnection(); var ps = c.prepareStatement("""
            WITH claimed AS (
                UPDATE jobs
                SET status = 'running', attempts = attempts + 1, lease_owner = ?,
                    lease_until = now() + make_interval(secs => ?), updated_at = now()
                WHERE id = (
                    SELECT id FROM jobs
                    WHERE (status = 'queued' AND run_at <= now())
                       OR (status = 'running' AND lease_until < now())
                    ORDER BY run_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1)
                RETURNING id, kind, payload::text, attempts, max_attempts),
            run AS (
                INSERT INTO runs (job_id, attempt, worker)
                SELECT id, attempts, ? FROM claimed)
            SELECT * FROM claimed""")) {
        ps.setString(1, NAME);
        ps.setDouble(2, LEASE_SECONDS);
        ps.setString(3, NAME);
        try (var rs = ps.executeQuery()) {
            if (!rs.next()) return null;
            return new Job(rs.getLong(1), rs.getString(2), JSON.readTree(rs.getString(3)),
                    rs.getInt(4), rs.getInt(5));
        }
    }
}
```

Read the inner `WHERE` carefully. A job is claimable if it's queued and due, **or** if it's running but its lease has expired. That second branch is the whole point of a lease: if a worker crashes, nobody renews its lease, and once the time passes the job becomes available again. No human has to notice.

Three more details:

- `attempts` goes up on **every** claim. Hold on to that; it becomes the fencing token below.
- `lease_until` is computed with the **database's** `now()`, never the worker's clock. Worker clocks can disagree by seconds ([Clocks](info:clocks) explains why), so ownership is decided by one clock only.
- The `runs` insert rides along in the same statement, so every execution that starts is recorded. That table is how we'll prove what happened in the experiments.

## Heartbeats

A job that runs longer than the lease would be taken away from a perfectly healthy worker. So while a job runs, a companion thread extends the lease, usually every third of the lease length:

```java
static void heartbeat(Job job, FutureTask<String> task, CountDownLatch done) {
    long periodMillis = (long) (LEASE_SECONDS * 1000 / 3);
    try {
        while (!done.await(periodMillis, TimeUnit.MILLISECONDS)) {
            try {
                if (!renew(job)) {
                    Log.warn("lease lost: another worker owns this job now",
                            "worker", NAME, "job", job.id(), "attempt", job.attempt());
                    task.cancel(true);            // interrupt the handler: stop wasting work
                    return;
                }
            } catch (SQLException e) {
                Log.warn("heartbeat failed", "job", job.id(), "error", e.toString());
            }
        }
    } catch (InterruptedException e) {
        Thread.currentThread().interrupt();
    }
}

static boolean renew(Job job) throws SQLException {
    try (var c = pool.getConnection(); var ps = c.prepareStatement("""
            UPDATE jobs SET lease_until = now() + make_interval(secs => ?)
            WHERE id = ? AND lease_owner = ? AND attempts = ? AND status = 'running'""")) {
        ps.setDouble(1, LEASE_SECONDS);
        ps.setLong(2, job.id());
        ps.setString(3, NAME);
        ps.setInt(4, job.attempt());
        return ps.executeUpdate() == 1;
    }
}
```

The renewal only matches if this worker still owns **this exact attempt**. Zero rows changed means someone else has the job now, and the worker cancels its own handler. `done.await(...)` doubles as the sleep: when the job finishes, the slot counts the latch down and the heartbeat exits at once.

And here is `run`, which ties them together. The handler runs on its own virtual thread inside a `FutureTask`, so the heartbeat can cancel it without disturbing the slot thread:

```java
static void run(Job job) throws InterruptedException {
    Log.info("job started", "worker", NAME, "job", job.id(), "attempt", job.attempt());
    var task = new FutureTask<>(() -> handle(job));
    Thread.ofVirtual().start(task);
    var done = new CountDownLatch(1);
    Thread.ofVirtual().start(() -> heartbeat(job, task, done));

    String result = null;
    String error = null;
    try {
        result = task.get();
    } catch (CancellationException e) {
        error = "lease lost";
    } catch (ExecutionException e) {
        error = String.valueOf(e.getCause().getMessage());
    } finally {
        done.countDown();                         // stops the heartbeat
    }
    // ... record the outcome: succeed(...) or fail(...), shown below ...
}
```

```warn header="The heartbeat must not share a thread with the work"
If the handler and the heartbeat ran on the same thread, a handler stuck in a slow call would stop the renewals, and the worker would lose a lease it deserved. Run the heartbeat separately. With virtual threads, one extra thread per running job costs next to nothing.
```

Cancelling works only if the handler is **interruptible**: `Thread.sleep`, blocking queues and most blocking I/O on virtual threads throw or abort when interrupted. A CPU-bound handler has to check `Thread.interrupted()` itself, or it keeps working after the lease is gone.

## The zombie worker

Leases and heartbeats handle crashes. Here's what they don't handle:

1. Worker A claims a job and starts working.
2. A **freezes**: a long garbage-collection pause, a suspended virtual machine, a container starved of CPU, a network that drops for a minute.
3. A's lease expires. Worker B claims the job and starts it.
4. A wakes up. It has no idea any time passed. It believes it still owns the job, finishes, and writes its result.

Now two workers think they completed the same job. If "writing the result" means charging a card or overwriting B's result, the data is wrong.

The obvious fix, "check that I still hold the lease right before writing", doesn't work. A can freeze **between the check and the write**. Any check done by the worker is already out of date by the time it acts on it. [Process pauses and fencing](info:process-pauses-fencing) looks at this problem in general; here we solve it for our table.

## Fencing tokens

The fix moves the decision into the storage layer. Every claim gets a number that only ever goes up, the **fencing token**. In our table that's the `attempts` column: each claim increments it. Every write a worker makes is conditional on its token still being the current one, in the same statement that does the write:

```java
// Fenced: only the current attempt may complete the job.
static boolean succeed(Job job, String result) throws SQLException {
    try (var c = pool.getConnection(); var ps = c.prepareStatement("""
            UPDATE jobs
            SET status = 'succeeded', result = ?::jsonb, lease_owner = NULL, lease_until = NULL,
                updated_at = now()
            WHERE id = ? AND lease_owner = ? AND attempts = ? AND status = 'running'""")) {
        ps.setString(1, result);
        ps.setLong(2, job.id());
        ps.setString(3, NAME);
        ps.setInt(4, job.attempt());
        return ps.executeUpdate() == 1;      // 0 rows: we're a stale worker, the result is discarded
    }
}
```

When A wakes up, it holds attempt 1, but the row is at attempt 2. The `WHERE` matches nothing, zero rows change, and A's result is thrown away. The database doesn't care what A believes. Correctness lives in one atomic, conditional write, not in the worker's opinion of itself.

![Worker A freezes, B takes over, A's late write is rejected](workers-leases-zombie.svg)

```smart header="The token is attempts"
Some designs add a dedicated column for the token (often called `lease_token` or `fencing_token`) and fill it from a sequence. Using `attempts` works the same way here, because each claim increments it in the same statement that sets the lease. What matters is that the number only goes up, and that every write checks it.
```

### Failing, retrying, giving up

A failed handler goes through the same fence. The job goes back to `queued` with a delay from exponential backoff with full jitter (the pattern from [Reliability patterns](info:reliability-patterns)), or to `dead` once its attempts are used up:

```java
static String fail(Job job, String error) throws SQLException {
    double backoff = Math.min(60, Math.pow(2, job.attempt()));               // 2, 4, 8, ... at most 60 s
    double delay = ThreadLocalRandom.current().nextDouble(backoff);          // full jitter
    try (var c = pool.getConnection(); var ps = c.prepareStatement("""
            UPDATE jobs
            SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END,
                run_at = now() + make_interval(secs => ?),
                last_error = ?, lease_owner = NULL, lease_until = NULL, updated_at = now()
            WHERE id = ? AND lease_owner = ? AND attempts = ? AND status = 'running'
            RETURNING status""")) {
        ps.setDouble(1, delay);
        ps.setString(2, error);
        ps.setLong(3, job.id());
        ps.setString(4, NAME);
        ps.setInt(5, job.attempt());
        try (var rs = ps.executeQuery()) {
            return rs.next() ? rs.getString(1) : null;        // null: fenced out
        }
    }
}
```

The end of `run`, in place of its comment, records the outcome through these fenced writes and logs `job succeeded`, `stale worker rejected: result discarded` (when the fence refuses the write), or `job failed` with the new status:

```java
    try {
        if (error == null && succeed(job, result)) {
            Log.info("job succeeded", "worker", NAME, "job", job.id(), "attempt", job.attempt());
        } else if (error == null) {
            Log.warn("stale worker rejected: result discarded", "worker", NAME, "job", job.id(), "attempt", job.attempt());
        } else {
            String status = fail(job, error);
            if (status == null) {
                Log.warn("stale worker rejected: result discarded", "worker", NAME, "job", job.id(), "attempt", job.attempt());
            } else {
                Log.info("job failed", "worker", NAME, "job", job.id(), "attempt", job.attempt(), "status", status, "error", error);
            }
        }
    } catch (SQLException e) {
        Log.error("could not record outcome", "worker", NAME, "job", job.id(), "error", e.toString());
    }
```

### The handlers

Three toy handlers, chosen by `kind`, are enough to test every path:

```java
static String handle(Job job) throws Exception {
    return switch (job.kind()) {
        case "sleep" -> {
            long ms = job.payload().path("ms").asLong(100);
            Thread.sleep(ms);
            yield "{\"slept_ms\":" + ms + "}";
        }
        case "flaky" -> {
            if (ThreadLocalRandom.current().nextBoolean()) throw new IOException("flaky failure");
            yield "{\"ok\":true}";
        }
        case "poison" -> throw new IllegalStateException("poison job always fails");
        default -> throw new IllegalArgumentException("unknown kind: " + job.kind());
    };
}
```

Run a worker next to the API:

```bash
WORKER_NAME=A SLOTS=4 LEASE_SECONDS=2 java -cp "target/classes:target/dependency/*" Worker
```

## Experiment 1: kill a worker

We submitted 12 jobs that each sleep 3 seconds, started worker A with 4 slots and a 2-second lease, and killed it with `kill -9` about 1.5 seconds later, while it held 4 jobs. Then we started worker B with the same settings. On a laptop:

```
jobs running on A at the kill : 4
all 12 jobs succeeded         : about 11 s after A started
jobs with 1 attempt           : 8
jobs with 2 attempts          : 4
rows in runs                  : 16   (A: 4, B: 12)
```

Read the last lines together. The 4 jobs A had started were started **again** by B once their leases expired: 16 executions for 12 jobs. That's **at-least-once execution**. But every job has exactly one recorded completion. The system guarantees the record, not the side effects, which is why handlers must be [idempotent](https://balaji1202.github.io/aiengineering.info/idempotency.html).

## Experiment 2: freeze a worker

We submitted one job that sleeps 4 seconds, let worker A (1 slot, 2-second lease) claim it, then froze A with `kill -STOP`: the closest thing to a long pause you can produce on demand. We started worker B. After A's lease expired, B claimed the job as attempt 2 and finished it. Then we woke A with `kill -CONT`. Final state and the logs (timestamps removed), from one of three identical trials:

```
jobs: succeeded | attempts 2 | owner none | {"slept_ms": 4000}

A: {"level":"INFO","msg":"job started","worker":"A","job":1,"attempt":1}
A: {"level":"WARN","msg":"lease lost: another worker owns this job now","worker":"A","job":1,"attempt":1}
A: {"level":"WARN","msg":"stale worker rejected: result discarded","worker":"A","job":1,"attempt":1}
B: {"level":"INFO","msg":"job started","worker":"B","job":1,"attempt":2}
B: {"level":"INFO","msg":"job succeeded","worker":"B","job":1,"attempt":2}
```

The zombie woke up, its heartbeat noticed the lost lease, and its handler, whose sleep had also run out during the freeze, tried to write anyway. The fence refused it. In other runs the two warnings appear in the other order; either way the stale result never lands. **The fence is the guarantee; the heartbeat is an optimization** that stops wasted work sooner.

In Java the realistic cause of such a pause isn't `SIGSTOP`; it's a stop-the-world garbage-collection pause, or a container throttled because it hit its CPU limit. A pause longer than the lease on a busy JVM is entirely possible, which is why the fence is required, not a nicety.

## Choosing the lease length

- **Short leases** recover quickly after a crash, but cause false takeovers when the system is merely slow, or a GC pause delays a heartbeat.
- **Long leases** waste time after a crash: the job waits out the whole lease.

A common rule: the lease is several times the heartbeat interval (we use 3×), and the heartbeat interval is much longer than a database round trip. Since fencing and idempotent handlers make a timing mistake harmless, you can tune the lease for recovery speed rather than fear.

```warn header="Pool size covers heartbeats too"
Each running job needs a connection for its claim, every heartbeat and its completion. They're held only briefly, but a pool smaller than the number of slots makes heartbeats queue behind claims, renewals arrive late, and leases get lost for no good reason. Size the worker's pool at least a little above `SLOTS`.
```

## Summary

- A **lease** is a lock with an expiry: a crashed worker's job comes back on its own.
- A **heartbeat**, on its own thread, extends the lease while the job runs; zero rows renewed means the lease is lost.
- A paused worker can wake up believing it still owns a job. Checking first doesn't help: it can pause between the check and the write.
- A **fencing token** (here `attempts`, incremented on every claim) checked in the same `UPDATE` that writes makes the database reject stale writers.
- Lease arithmetic uses the database's clock.
- Execution is at-least-once, completion is recorded once: handlers must be idempotent.
