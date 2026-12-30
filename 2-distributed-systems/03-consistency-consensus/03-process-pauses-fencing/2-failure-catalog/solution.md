A catalog for a job-processing service (an API that accepts jobs into PostgreSQL, and workers that claim them with leases):

| Component or interaction | Failure | How we detect it | Effect | Mitigation | Residual risk |
|---|---|---|---|---|---|
| Worker | Crashes mid-job | Lease expires | Job delayed by up to one lease | Another worker claims it | Handler may run twice: must be idempotent |
| Worker | Freezes, then wakes | Its fenced update affects 0 rows | Two workers think they own the job | Fencing token in the `UPDATE` | Wasted work |
| API to database | Slow (gray failure) | p99 latency, pool wait time | Requests queue and time out | Pool limits, timeouts, load shedding | Tail latency during the slowdown |
| API to database | Down | Readiness probe fails | No new jobs accepted | Return 503; clients retry with jitter | Submissions lost if clients give up |
| Client to API | Reply lost after create | Not directly | Client retries | Idempotency key | Key must be created when the user acts |
| PostgreSQL primary | Fails over to an async replica | Monitoring | Last commits lost | Accept, or use synchronous replication | Seconds of data loss |
| Network | Partition between API and database | Timeouts | API can't work | Fail fast with 503 | Partial availability |
| Clocks | Skew between app servers | NTP monitoring | Lease timing differs per server | Compute leases with the database's `now()` | None between app servers |
| Deploy | Rolling update drops requests | Error-rate spike | Brief errors | Readiness gates, drain on SIGTERM | Requests longer than the drain time |
| Queue | Backlog grows | `jobs_ready` gauge and alert | Delays | Scale workers | A dependency's rate limit caps scaling |
| Job handler | Calls an external API that times out | Error metric | Job retried | Idempotency key towards the external API | External API without idempotency: duplicates |
| Disk | Fills up | Disk-usage alert | Database stops accepting writes | Alert at 80%, retention on logs | Sudden bursts |

Classification: the first two rows are handled automatically; the database rows, the queue and the disk are escalated; "reply lost after create" was undetected until idempotency keys were added; the async-replica failover is accepted (documented: a few seconds of jobs may need resubmitting).

The three most dangerous undetected rows in a first draft are usually: duplicated external side effects from a handler that runs twice, lost replies without idempotency keys, and gray failures that every health check passes. For each, the next step is a metric or a test that breaks it on purpose (`kill -9` a worker mid-job, `kill -STOP` one past its lease) and shows the mitigation works.

A good catalog lists slowness, duplication and partial failure, not only crashes, and grows a row after every incident.
