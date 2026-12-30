1. API errors:

   ```
   (sum(rate(http_requests_total{route="/jobs",code=~"5.."}[5m])) or vector(0))
     /
   sum(rate(http_requests_total{route="/jobs"}[5m]))
   > 0.01
   ```

   `for: 5m`. First check: the API's logs for `handler failed` lines, and `/readyz` (is the database reachable?). The `or vector(0)` keeps the numerator defined before the first 5xx; without it the division has no data, which happens to mean "don't fire" here, but the same query on a dashboard shows a gap instead of 0%.

2. Queue age:

   ```
   max(jobs_oldest_ready_age_seconds) > 120
   ```

   `for: 2m`. First check: `jobs_ready` (is the backlog growing?), the workers' `jobs_finished_total` rate (are they finishing anything at all?), and whether workers are running. Waiting jobs plus idle workers point at workers that can't claim (database, deploy); waiting jobs plus busy workers point at too little capacity or slow handlers.

Both are symptoms users feel. Neither mentions CPU.
