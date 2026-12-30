1. Worker A claims job 42 at t = 0; the lease runs until t = 2.
2. At t = 2 the lease expires while A is still working. Worker B's claim query sees a `running` job with `locked_until < now()` and claims it: `attempts` goes up, and the lease moves to t = 4.
3. Now two workers run job 42 at once. At t = 4, B's lease expires too, and a third worker may join.
4. A finishes at t = 5 and inserts the effect; B finishes later and its insert does nothing (`ON CONFLICT DO NOTHING`). Both mark the job `done`.

What still holds: the effect happens **once**, thanks to the unique key. What's lost: the work is done two or three times (wasted capacity, and repeated calls to the slow API that's already struggling), `attempts` climbs without real failures, so a slow job can end up `dead` after five "attempts" that never failed. And if the effect is external and not idempotent, it really happens twice.

Fixes:

- **Heartbeats**: while working, the worker extends its own lease every second or so (`UPDATE jobs SET locked_until = now() + interval '2 seconds' WHERE id = ? AND status = 'running'`). A crashed worker stops heartbeating, so recovery stays fast, but a slow, live worker keeps its job.
- **Check ownership when finishing**: record who holds the lease (a worker id or a claim counter) and make the final update conditional on it, so a worker that lost its lease can't overwrite the new owner's state. That claim counter is a **fencing token**.

[Workers and leases](info:workers-leases) builds both, and [process pauses and fencing](info:process-pauses-fencing) explains why a worker can't simply check the clock to know whether it still holds its lease.
