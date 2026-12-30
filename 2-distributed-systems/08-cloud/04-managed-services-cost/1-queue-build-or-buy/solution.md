One reasonable answer:

1. **Differentiator?** No. Running a queue isn't what the product sells.
2. **Who operates it?** The Postgres queue is operated by whoever already operates Postgres, which we pay for anyway (managed). A managed queue needs no operation at all, but adds a second system to understand and monitor.
3. **Failure consequences?** Today a job submission and the application's own data can be written in **one transaction**: either both happen or neither. With an external queue, that guarantee is gone, and we need the [outbox pattern](info:outbox) to avoid lost or phantom jobs. That's the biggest cost of moving.
4. **Cost?** At our volume the Postgres queue costs a share of an existing database. A managed queue charges per request; at tens of millions of jobs a month it's cheap, but not free, and claiming, heartbeats and status lookups each become requests too.
5. **Lock-in and exit?** The Postgres queue is a table and some SQL: easy to move. Managed queues differ in semantics (visibility timeouts instead of our leases, delivery guarantees, ordering), so leaving one later means rework.
6. **Compliance?** Both keep data in our chosen region; no difference.

**Recommendation:** keep the Postgres queue. It's transactional with our data, already operated, and comfortably within capacity ([the load test](info:load-test) showed the claim query stays fast with a million finished jobs).

**What would change it:** sustained load where queue traffic becomes a significant share of the database's write capacity, or a need for fan-out to many independent consumers. At that point a managed queue plus an outbox, or a log like Kafka ([The log abstraction](info:log-abstraction)), starts to pay for its complexity.
