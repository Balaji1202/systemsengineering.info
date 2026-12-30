# Design first: the RFC

Before a team builds something that will take weeks, someone writes a short document: the problem, the proposed design, the options considered, and the risks. Teams call that document an **RFC** (request for comments) or a **design doc**. Writing one before the code is a habit worth building early, for a simple reason: a mistake found in a one-page document costs an hour to fix, and the same mistake found after three weeks of code costs three weeks.

This chapter is a project. Over six articles we build one real service from an empty directory to a containerized, observable, load-tested system, using what the previous chapters taught. This article designs it on paper.

## The project: a durable task scheduler

Clients submit **jobs**, workers run them, and no job is ever lost or recorded as completed twice, even when workers crash or freeze. Think "send this email", "generate this report", "call this slow API": work that shouldn't happen inside the HTTP request.

It's a real pattern. It's the heart of tools like Sidekiq, Celery and Temporal, and of most companies' internal job systems. It also pulls together everything so far: the Postgres-backed queue from [A reliable job worker](info:job-worker), [idempotency and retries with backoff](info:reliability-patterns), [indexes](info:indexes) and [query plans](info:query-plans), and the threads of [How servers work](info:threads-event-loops).

### Why plain JDK and JDBC, no framework

We build it with the JDK's own HTTP server (`com.sun.net.httpserver`), plain JDBC, the HikariCP connection pool and Jackson. No Spring.

That's a deliberate teaching choice, not advice for your day job. A framework handles request routing, error mapping, health endpoints, graceful shutdown, metrics and connection pools for you, and that's exactly why it's hard to see what each of those things *is*. Here you write each one in a few lines, so when a framework does it for you later, you know what it's doing and what can go wrong. If you want to compare, java.info builds a similar service with Spring Boot in its [project chapter](https://balaji1202.github.io/java.info/project-plan.html).

## The RFC template

Keep it to one or two pages. Each heading gets a few sentences, not paragraphs:

1. **Problem and goals.** What are we building, for whom, and how will we know it works? Goals must be **measurable**.
2. **Non-goals.** What we're deliberately *not* building. This stops scope creep and makes reviewers critique the design you actually intend.
3. **API.** The two or three operations, with their meanings: success, retries, errors.
4. **Data model.** Tables, keys, and the constraints that carry correctness.
5. **Architecture.** Components and how data flows between them, with a diagram.
6. **Failure modes.** What happens when each part fails. This is the section that matters most.
7. **Capacity.** The target load and a back-of-the-envelope estimate.
8. **Alternatives considered.** What else we could have done, and why not.
9. **Rollout and risks.** How we'll test it, and what could go wrong.

## The RFC for our scheduler

Here is the complete RFC. Read it critically: the tasks at the end ask you to find what it missed.

### 1. Problem and goals

Application code needs to run work in the background reliably. Goals:

- A submitted job runs to completion **at least once**, and its completion is **recorded exactly once**.
- A crashed or frozen worker never loses a job.
- Clients can safely retry a submission.
- Sustain 2,000 submissions per second and 500 completions per second on one small database.
- p99 submission latency under 100 ms at that load.

### 2. Non-goals

No workflows or dependencies between jobs, no cron-style recurring jobs, no multi-region, no UI. Jobs run roughly in order of their `run_at` time; there are no priorities.

### 3. API

- `POST /jobs` with a JSON body `{"kind": ..., "payload": {...}}` and an optional `Idempotency-Key` header. Returns `201` with the new job id, or `200` with the existing id if the key was seen before.
- `GET /jobs/{id}` returns the status, the number of attempts and the last error.
- `GET /healthz`, `GET /readyz`, `GET /metrics` for the platform.
- Workers are a separate process. They claim jobs directly from the database; there's no API for them.

### 4. Data model

One `jobs` table: `id`, `idem_key` (unique), `kind`, `payload`, `status` (`queued`, `running`, `succeeded` or `dead`), `attempts`, `max_attempts`, `run_at`, `lease_owner`, `lease_until`, `last_error`, `result`.

A **partial index** on `run_at` covering only rows whose status is `queued` or `running`, so claiming stays fast however many finished jobs pile up. A `runs` table records every execution that starts, so we can prove what happened.

### 5. Architecture

Clients call the API, and the API writes to Postgres. Workers poll Postgres, claim a job with `FOR UPDATE SKIP LOCKED`, take a time-limited **lease** on it, run the handler, and write the result. Prometheus, a monitoring server, regularly fetches ("scrapes") metrics from both the API and the workers; [Observability](info:observability-red) sets it up.

![Architecture of the task scheduler](capstone-rfc-architecture.svg)

### 6. Failure modes

| Failure | Detection | Effect | Mitigation |
|---|---|---|---|
| Worker crashes mid-job | Lease expires | Job delayed by up to one lease | Another worker claims it; handlers must be idempotent |
| Worker freezes, then wakes up | Its attempt number is no longer current | Two workers think they own the job | **Fencing**: a write only applies if it comes from the current attempt |
| Duplicate submission | Unique idempotency key | Would run twice | The insert conflicts; return the existing job |
| Job always fails | Attempts reach the maximum | Wastes capacity forever | Mark it `dead`, keep the error, alert |
| Database slow or down | Readiness check fails | API can't accept work | Return `503`; clients retry with jitter |
| Thundering herd after an outage | Queue-depth metric | Workers hammer the database | Jittered polling and backoff |
| API stopped during a deploy | `SIGTERM` | In-flight requests dropped | Graceful shutdown that drains first |

### 7. Capacity

2,000 inserts per second at about 300 bytes each is about 600 KB per second, roughly 50 GB per day if kept forever. So finished jobs are deleted or archived after 7 days, and the hot path stays on the small partial index. A single Postgres instance handles thousands of simple inserts per second, so one instance is enough; the first limits will be connection count and disk flushes. [The load test](info:load-test) checks this estimate.

### 8. Alternatives considered

- **A Redis list or stream:** faster, but weaker durability and no transaction shared with the application's data ([Redis](info:redis) covers the trade-offs).
- **Kafka:** built for event streams, heavy for a task queue where per-job retries, delays and status lookups matter (we meet it in [the log abstraction](info:log-abstraction)).
- **A managed queue such as SQS:** a good production choice, but it hides the mechanisms this project is here to teach.

Postgres wins on simplicity and correctness at this scale.

### 9. Rollout and risks

Build in stages. Test crash recovery with `kill -9` and freezes with `kill -STOP`. Load test before declaring it done. The biggest risk: a handler that isn't idempotent, since execution is at-least-once. Document that requirement where handler authors will see it.

```smart header="RFC, design doc, ADR"
Names vary by company. An RFC or design doc describes a whole piece of work before it starts. An **ADR** (architecture decision record) is shorter: one decision, its context and consequences, kept forever next to the code. [Maintainability and ADRs](info:maintainability-adr) covers them, and [Design documents](info:design-docs) returns to the RFC with a reviewer's eye.
```

## Reviewing your own RFC

Before you send an RFC to anyone, check it against three questions:

- **Could a stranger build this from the document?** If not, the API and data model are too vague.
- **Does every failure mode have a detection and a mitigation?** An empty "mitigation" cell is a bug you just found for free.
- **Are the goals measurable?** "Fast" isn't a goal. "p99 under 100 ms at 2,000 requests per second" is, because a load test can say yes or no.

```warn header="Failure handling shapes the data model"
It's tempting to design the happy path now and "add error handling later". Here that doesn't work: the lease columns, the attempt counter, the unique idempotency key and the `dead` status all exist *because* of the failure-mode table. Bolting them onto a running system means migrations, backfills and a period where the guarantees don't hold.
```

What usually goes wrong with design documents:

- **No non-goals.** The project grows until it never ships.
- **Only the happy path.** See the warning above.
- **No capacity math.** A design that works at 10 requests per second can be impossible at 1,000.
- **Hidden alternatives.** A reviewer proposes the option you already rejected, and everyone's time is wasted because you didn't write down why.

## What we'll build

The rest of the chapter turns this RFC into code:

1. [The ingestion API](info:ingestion-api): `POST /jobs`, idempotency, structured logs, health probes and graceful shutdown.
2. [Workers, leases and fencing](info:workers-leases): claiming, heartbeats, and the zombie-worker problem.
3. [Containers](info:containerize): a multi-stage image, the JVM inside a container, and Compose.
4. [Observability](info:observability-red): metrics, the RED method, queue gauges and trace context.
5. [The load test](info:load-test): find the bottleneck and prove the fix.

You'll need Java 25, Docker, and a Postgres 18 database. The finished project is five Java files, a `schema.sql`, a `pom.xml`, a `Dockerfile` and a `compose.yaml`.

## Summary

- Write the design before the code: mistakes on paper are cheap.
- An RFC has goals (measurable), non-goals, API, data model, architecture, failure modes, capacity, alternatives, and rollout.
- The failure-mode table is the most important section, and it drives the data model.
- We'll build a durable task scheduler on Postgres with plain JDK and JDBC, to see what frameworks normally do for us.
