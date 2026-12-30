# A reliable job worker

A customer pays, and "send the receipt" goes to a background job. Then a worker crashes mid-job, the email provider fails twice, a deploy stops the process, and one malformed job fails every time. Each receipt should still go out exactly once, or end up where a person can see why it didn't.

This chapter has given you every part needed. Here you assemble them into a production-shaped **job worker** that uses PostgreSQL as its queue, and test it with failures, not the happy path.

## A worker that never loses a job

[Message queues](info:message-queues) used a broker. For many systems, the database you already have is a perfectly good queue: jobs are rows, and claiming a job is an `UPDATE`. You get transactions, durability, and backups for free, and one fewer system to run. It works comfortably up to thousands of jobs per second; beyond that, or when many services need the same events, use a broker.

The design applies [a worker's life](info:reliability-patterns#a-workers-life) from reliability patterns:

- Jobs live in a `jobs` table with a **status** (`ready`, `running`, `done`, `dead`), an **attempts** counter, a **run_at** time, and a **locked_until** time.
- A worker **claims** a job with `FOR UPDATE SKIP LOCKED`, so several workers never take the same one. Claiming bumps `attempts` and sets `locked_until`: a **lease**, a claim that expires on its own.
- If a worker **crashes**, nobody touches its job, the lease expires, and another worker takes it.
- On **failure**, the job goes back to `ready` with `run_at` set to now plus a [jittered backoff](info:reliability-patterns#retries-done-carefully), or to `dead`, this queue's dead letter, after five attempts.
- The job's **effect** is recorded under a unique key, the job id, so repeating the work can't repeat the effect: the [idempotency](info:reliability-patterns#idempotency) trick.
- On **SIGTERM**, the worker stops claiming and finishes the job in hand.

![Job states: ready, running, done, dead](job-worker-states.svg)

### Claiming with SKIP LOCKED

The heart of the worker is one statement:

```sql
UPDATE jobs SET status = 'running', attempts = attempts + 1,
                locked_until = now() + make_interval(secs => 2)
WHERE id = (SELECT id FROM jobs
            WHERE (status = 'ready' AND run_at <= now())
               OR (status = 'running' AND locked_until < now())
            ORDER BY run_at
            FOR UPDATE SKIP LOCKED
            LIMIT 1)
RETURNING id, attempts, payload;
```

The inner `SELECT` finds the oldest runnable job: a ready job that's due, or a running job whose lease has expired because its worker died. `FOR UPDATE` locks that row, as in [locks and deadlocks](info:locks-deadlocks). The interesting part is what a second worker does when it reaches the same row at the same moment:

- With plain `FOR UPDATE`, it **waits** for the first worker's lock. When the lock is released, it re-checks the row, finds it's no longer runnable, and moves to the next row, where it collides with the other waiters again. The result is correct, but the workers mostly queue behind each other, and adding workers barely helps.
- With `SKIP LOCKED`, it **skips** rows that someone has locked and locks the next free one. Four workers polling at once each get a different job, with no waiting and no duplicates.

`SKIP LOCKED` is meant for queue-like tables, where any available row will do. Don't use it where you need *that particular* row: it silently returns nothing instead of waiting.

The statement runs in its own short transaction, and the claim is recorded in the row (`running`, plus the lease), so the worker holds no transaction or lock during the slow work. Holding the row lock for the whole job would recover from crashes for free (the transaction rolls back), but a transaction open for minutes ties up a connection and keeps old row versions alive, which [how Postgres stores data](info:postgres-storage) explains is bad for the whole database. The partial index `jobs_runnable` keeps the search cheap however many finished jobs pile up.

### The worker

Here's the whole program. It needs the PostgreSQL JDBC driver (`org.postgresql:postgresql:42.7.15`) in `lib/`, and `PGPASSWORD` set, as in [the setup](info:setup). The hostile workload is part of it, clearly marked:

```java
import java.sql.*;
import java.util.ArrayList;
import java.util.concurrent.ThreadLocalRandom;

public class JobWorker {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/shop");
    static final double LEASE_SECONDS = 2;          // short, for the experiment; minutes in production
    static final long BASE_BACKOFF_MS = 100, MAX_BACKOFF_MS = 2_000;
    static final int MAX_ATTEMPTS = 5;
    static volatile boolean stopping = false;

    record Job(long id, int attempts, String payload) {}

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // Take one runnable job: ready and due, or running with an expired lease (its worker died)
    static Job claim(Connection db) throws SQLException {
        try (var ps = db.prepareStatement("""
                UPDATE jobs SET status = 'running', attempts = attempts + 1,
                                locked_until = now() + make_interval(secs => ?)
                WHERE id = (SELECT id FROM jobs
                            WHERE (status = 'ready' AND run_at <= now())
                               OR (status = 'running' AND locked_until < now())
                            ORDER BY run_at
                            FOR UPDATE SKIP LOCKED
                            LIMIT 1)
                RETURNING id, attempts, payload""")) {
            ps.setDouble(1, LEASE_SECONDS);
            try (var rs = ps.executeQuery()) {
                return rs.next() ? new Job(rs.getLong(1), rs.getInt(2), rs.getString(3)) : null;
            }
        }
    }

    static void process(Connection db, Job job) throws SQLException {
        hostile(job, "before");
        try (var ps = db.prepareStatement(                       // the effect, idempotent by job id
                "INSERT INTO effects (job_id) VALUES (?) ON CONFLICT DO NOTHING")) {
            ps.setLong(1, job.id());
            ps.executeUpdate();
        }
        hostile(job, "after");
        try (var ps = db.prepareStatement("UPDATE jobs SET status = 'done', last_error = NULL WHERE id = ?")) {
            ps.setLong(1, job.id());
            ps.executeUpdate();
        }
    }

    static long backoffMs(int attempt) {
        long cap = Math.min(BASE_BACKOFF_MS << attempt, MAX_BACKOFF_MS);
        return ThreadLocalRandom.current().nextLong(cap);         // full jitter
    }

    // Back to ready after a jittered delay, or dead once the attempts are used up
    static void fail(Connection db, Job job, Exception e) throws SQLException {
        boolean dead = job.attempts() >= MAX_ATTEMPTS;
        try (var ps = db.prepareStatement("""
                UPDATE jobs SET status = ?, last_error = ?, locked_until = NULL,
                                run_at = now() + make_interval(secs => ?)
                WHERE id = ?""")) {
            ps.setString(1, dead ? "dead" : "ready");
            ps.setString(2, e.getMessage());
            ps.setDouble(3, dead ? 0 : backoffMs(job.attempts()) / 1000.0);
            ps.setLong(4, job.id());
            ps.executeUpdate();
        }
    }

    static void work() {
        try (var db = connect()) {
            while (!stopping) {
                Job job = claim(db);
                if (job == null) {
                    if (nothingLeft(db)) return;
                    Thread.sleep(100);                            // idle: poll again shortly
                    continue;
                }
                try {
                    process(db, job);
                } catch (Crash c) {
                    // the "process died" mid-job: it reports nothing, and the lease will expire
                } catch (Exception e) {
                    fail(db, job, e);
                }
            }
        } catch (SQLException | InterruptedException e) {
            System.err.println(Thread.currentThread().getName() + " stopped: " + e);
        }
    }

    static boolean nothingLeft(Connection db) throws SQLException {
        try (var rs = db.createStatement().executeQuery(
                "SELECT count(*) FROM jobs WHERE status IN ('ready', 'running')")) {
            rs.next();
            return rs.getInt(1) == 0;
        }
    }

    // --- the hostile workload ---------------------------------------------------
    static class Crash extends RuntimeException {}

    static void hostile(Job job, String when) {
        long id = job.id();
        boolean first = job.attempts() == 1;
        if (when.equals("before")) {
            if (id == 13) throw new RuntimeException("poison message: always fails");
            if (id % 25 == 0 && first) throw new Crash();
            if (id % 7 == 0 && ThreadLocalRandom.current().nextBoolean())
                throw new RuntimeException("flaky downstream");
        } else if (id % 10 == 5 && first) {
            throw new RuntimeException("failed after doing the work");
        }
    }

    // --- setup and report -------------------------------------------------------
    static void seed() throws SQLException {
        try (var db = connect(); var st = db.createStatement()) {
            st.execute("""
                DROP TABLE IF EXISTS effects, jobs;
                CREATE TABLE jobs (
                    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    payload      text        NOT NULL,
                    status       text        NOT NULL DEFAULT 'ready'
                                 CHECK (status IN ('ready', 'running', 'done', 'dead')),
                    attempts     int         NOT NULL DEFAULT 0,
                    run_at       timestamptz NOT NULL DEFAULT now(),
                    locked_until timestamptz,
                    last_error   text);
                CREATE INDEX jobs_runnable ON jobs (run_at) WHERE status IN ('ready', 'running');
                CREATE TABLE effects (
                    job_id  bigint PRIMARY KEY REFERENCES jobs (id),
                    done_at timestamptz NOT NULL DEFAULT now());
                INSERT INTO jobs (payload) SELECT 'send receipt ' || g FROM generate_series(1, 200) g;""");
        }
        System.out.println("seeded 200 jobs");
    }

    static void report() throws SQLException {
        try (var db = connect(); var st = db.createStatement();
             var rs = st.executeQuery("""
                SELECT (SELECT count(*) FROM jobs WHERE status = 'done'),
                       (SELECT count(*) FROM jobs WHERE status = 'dead'),
                       (SELECT count(*) FROM effects),
                       (SELECT count(*) FROM jobs j WHERE status = 'done'
                          AND NOT EXISTS (SELECT 1 FROM effects e WHERE e.job_id = j.id)),
                       (SELECT status || ': ' || last_error FROM jobs WHERE id = 13)""")) {
            rs.next();
            System.out.printf("done=%d dead=%d effects=%d done-without-effect=%d%njob 13 -> %s%n",
                    rs.getInt(1), rs.getInt(2), rs.getInt(3), rs.getInt(4), rs.getString(5));
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length > 0 && args[0].equals("seed")) { seed(); return; }

        var workers = new ArrayList<Thread>();
        for (int i = 1; i <= 4; i++) workers.add(Thread.ofPlatform().name("worker-" + i).start(JobWorker::work));

        Runtime.getRuntime().addShutdownHook(new Thread(() -> {   // runs on SIGTERM and Ctrl+C
            if (workers.stream().noneMatch(Thread::isAlive)) return;
            stopping = true;                                      // stop claiming new jobs
            for (var t : workers) {
                try { t.join(); } catch (InterruptedException ignored) {}   // finish the job in hand
            }
            System.out.println("shutdown: workers drained");
        }));

        long start = System.nanoTime();
        for (var t : workers) t.join();
        if (stopping) return;                                     // shutting down: the hook reports
        System.out.printf("finished in %.1f s%n", (System.nanoTime() - start) / 1e9);
        report();
    }
}
```

`process` performs the effect first, idempotently, then marks the job done. Here the effect is a row in `effects`, standing in for "the receipt email was sent". If the effect really lived in the jobs database, one transaction could cover both and there'd be no gap. Real effects usually live elsewhere (an email provider, a payment API), so the worker must survive a crash between "effect done" and "status recorded". The unique key on the effect makes that safe.

The timings are tiny so the experiment runs quickly: a 2-second lease, 100 ms base backoff, 2 s maximum. In production, leases are minutes, sized to the longest job.

### Graceful shutdown

The JVM runs **shutdown hooks** on SIGTERM and on Ctrl+C (SIGINT). The hook sets `stopping`, so the loops claim no new jobs, and joins the worker threads, so each finishes the job in hand. Three cautions:

- Hooks run concurrently with each other while the rest of the application shuts down. Keep them simple.
- An orchestrator waits only so long before sending SIGKILL (Kubernetes: 30 seconds by default). The hook must finish within that.
- `kill -9` (SIGKILL) runs no hooks at all. That's what the lease is for.

## Test it with a hostile workload

The `hostile` method makes `process` misbehave on purpose:

- job 13 always fails: a poison message;
- every multiple of 25 "crashes" on its first attempt: it reports nothing, as if the process died;
- every job whose id ends in 5 does its work, then fails on its first attempt: the hardest case for idempotency;
- multiples of 7 fail at random, half the time.

Seed 200 jobs and run four workers until nothing is `ready` or `running`:

```bash
java -cp 'lib/*' JobWorker.java seed
java -cp 'lib/*' JobWorker.java
```

Three runs:

```
finished in 5.4 s
done=197 dead=3 effects=197 done-without-effect=0
job 13 -> dead: poison message: always fails

finished in 4.3 s
done=197 dead=3 effects=197 done-without-effect=0
job 13 -> dead: poison message: always fails

finished in 5.7 s
done=198 dead=2 effects=198 done-without-effect=0
job 13 -> dead: poison message: always fails
```

What the numbers show:

- The poison message ended **dead** after five attempts, with its reason, instead of looping forever.
- The "crashed" jobs were recovered once their 2-second leases expired; waiting out leases and backoffs is most of the run time.
- Jobs that did the work and then failed were retried, and the unique effect kept the work to **once**: effects always equal done jobs.
- The dead count varies because the multiples of 7 fail at random: failing five times in a row (1 in 32) ends a job dead by bad luck.

The **invariant** never varies: every job is either done with exactly one effect, or dead with a recorded reason. That's the property to test, not "all 200 succeeded".

### The SIGTERM test

Seed again, start the worker, and send SIGTERM while it's busy:

```bash
java -cp 'lib/*' JobWorker.java seed
java -cp 'lib/*' JobWorker.java & sleep 2.7; kill -TERM $!; wait $!; echo "exit code $?"
```

```
shutdown: workers drained
exit code 143
```

The point is to stop it mid-run. Your machine may get through the jobs faster than ours did; if the table below shows no `running` jobs, seed again and try a shorter sleep, such as 1.5 seconds. Then look at the table:

```sql
SELECT status, count(*) FROM jobs GROUP BY status ORDER BY status;
```

```
 status  | count
---------+-------
 dead    |     2
 done    |   188
 ready   |     2
 running |     8
```

Exit code 143 is 128 + 15 (SIGTERM's number): the normal result of being asked to stop. The 8 `running` jobs are exactly 25, 50, ..., 200, the ones that "crashed" and are waiting for their leases to expire; nothing the workers were doing at shutdown was left half-finished. The 2 `ready` jobs were waiting out a backoff. Starting the worker again, without seeding, finished the rest:

```
finished in 0.3 s
done=196 dead=4 effects=196 done-without-effect=0
job 13 -> dead: poison message: always fails
```

## What goes wrong in real systems

- **A worker that holds a transaction during slow work**, tying up connections and row versions.
- **A lease shorter than the job.** A second worker starts the same job while the first is still on it. The unique effect protects the data, but the work is wasted, and the first worker's "done" can land after the second has started. Long jobs renew their lease with a heartbeat; [workers, leases and fencing tokens](info:workers-leases) builds that.
- **Unbounded retries**, or no dead state.
- **A shutdown hook that waits forever**, until the orchestrator kills the process anyway.
- **Swallowing `InterruptedException`** in a worker loop, so it never stops.

## Summary

- PostgreSQL makes a good job queue. `FOR UPDATE SKIP LOCKED` lets many workers claim different jobs without waiting on each other; plain `FOR UPDATE` makes them queue.
- Claim in a short transaction and record a lease (`locked_until`), so jobs of dead workers come back. Failures retry with jittered backoff, then go `dead`.
- Record each job's effect under a unique key, so a job that runs twice has its effect once.
- On SIGTERM, stop claiming, finish the job in hand, and exit.
- Test the invariant under hostile workloads and shutdowns: every job done with exactly one effect, or dead with a reason.
