One reasonable version:

```text
# ADR-001: Use Postgres as the job queue

Status: Accepted (2026-02-03)

## Context
The ingestion API enqueues about 50 jobs/s at peak (200/s in load tests), and workers
must not lose a job if they crash. We already run Postgres for the data the jobs write,
and the team has no experience operating a broker.

## Decision
Store jobs in a `jobs` table. Workers claim them with
SELECT ... FOR UPDATE SKIP LOCKED and a lease that expires if the worker dies.

## Alternatives considered
- RabbitMQ: purpose-built, but a second system to run, and enqueueing a job would no longer
  be in the same transaction as the data it refers to (we'd need an outbox).
- Redis lists: fast, but losing Redis would lose queued jobs unless we enable AOF with
  fsync on every write.
- Kafka: built for high-throughput streams with replay; far more than 50 jobs/s needs.

## Consequences
Enqueueing is transactional with the business write: no lost or orphaned jobs.
Polling adds load to Postgres; dead jobs need a cleanup job and a partial index.
Revisit if the queue passes 1,000 jobs/s, if job polling exceeds 10% of database CPU,
or if other teams need to consume the same events.
```

What makes it useful: the numbers (50/s, 200/s), the transactional argument that would otherwise be forgotten, the rejected options with reasons, and revisit conditions someone can actually check.
