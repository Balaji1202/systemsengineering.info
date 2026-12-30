importance: 4

---

# Prove the drain

Add a temporary `/slow` route that sleeps 3 seconds before answering. Then show, with a script, that:

1. A request to `/slow` that is in flight when the process gets `SIGTERM` still completes with `200`.
2. `/readyz` returns `503` during the drain.
3. A new request after the process exits is refused.

Then set `DRAIN_DELAY_MS=0` and change `server.stop(10)` to `server.stop(0)`. What happens to the in-flight request now? Remove the route when you're done.
