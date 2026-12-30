1. The worker claims the job (attempts 1), crashes, restarts. The lease expires, the expired-lease branch of the claim matches, and some worker claims it again (attempts 2), and crashes. This repeats forever: attempts climbs past `max_attempts` because only `fail()` checks it. Worse, each claim takes down a worker and the jobs it held, so one poison job slowly destroys the fleet's throughput.

2. Two changes. First, the expired-lease branch of the claim only takes jobs that still have attempts left:

```sql
SELECT id FROM jobs
WHERE (status = 'queued' AND run_at <= now())
   OR (status = 'running' AND lease_until < now() AND attempts < max_attempts)
ORDER BY run_at
FOR UPDATE SKIP LOCKED
LIMIT 1
```

Second, something has to move the remaining ones to `dead`. A worker can run this when it finds nothing to claim:

```sql
UPDATE jobs
SET status = 'dead', last_error = 'lease expired with no attempts left',
    lease_owner = NULL, lease_until = NULL, updated_at = now()
WHERE status = 'running' AND lease_until < now() AND attempts >= max_attempts
```

With two expired jobs, one at 5 of 5 attempts and one at 2 of 5, the update marks the first `dead` and the claim then returns only the second. The claim still uses the `jobs_runnable` partial index, since both branches are inside its `status IN ('queued', 'running')` condition.

Alert on dead jobs: a job that keeps killing workers is a bug someone has to look at.
