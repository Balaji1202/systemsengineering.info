1. Little's Law per kind of request, then add them up:
   - normal requests: 120 per second × 0.05 s = 6 connections,
   - reports: 2 per second × 2 s = 4 connections,
   - in total about **10 connections** in use on average.

2. No. A pool of 10 is exactly the average, so any burst above average queues, and Little's Law describes averages: half the time you're above them. With 6 reports per second, reports alone need 6 × 2 = 12 connections, more than the whole pool. Reports take every connection, normal 50 ms requests wait behind them for a free one, their latency jumps from milliseconds to seconds, and callers start timing out and retrying. That's pool exhaustion.

3. Averages hide bursts and slow outliers. Size for the peak rate and for the slower percentiles of hold time, not the mean, and keep headroom. Often the better fix is structural: give slow work like reports its own small pool (or a read replica) so it can't starve the fast path. And remember the database's own limit: several instances of the service, each with its own pool, all count against it.
