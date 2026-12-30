Some good candidates (yours may differ):

| Failure | Detection | Effect | Mitigation |
|---|---|---|---|
| A job kills its worker every time (out of memory, a native crash) | The same job reaches many attempts while worker restarts spike | The job is claimed forever, and each claim takes down a worker | The claim must also respect `max_attempts`: a job whose lease expired and whose attempts are used up becomes `dead` instead of being claimed again |
| Worker clocks disagree | Not detectable from the workers themselves | Leases expire early or late if workers compare their own clocks | Do all lease arithmetic with the database's `now()`, never the worker's clock |
| Database disk fills up (finished jobs never deleted) | Disk-usage alert, rising insert latency | Writes fail, the whole service stops | Retention job that deletes finished jobs after 7 days; alert well before the disk is full |
| A client retries without backoff, or never stops | Request rate per client, rate of `200` duplicates | Load spikes, healthy clients slowed | [Rate limiting](info:rate-limiting) per client; document that clients must back off with jitter |
| The handler's external API is down | Error rate per job kind | Every job of that kind fails and burns attempts | Backoff with a cap; maybe a circuit breaker per kind so jobs wait instead of failing |
| Payload too large | Request size | Memory pressure, slow rows | Cap the body size and reject with `413` |

The first row is a real gap in the design: [Workers, leases and fencing](info:workers-leases) leaves it to you as a task.
