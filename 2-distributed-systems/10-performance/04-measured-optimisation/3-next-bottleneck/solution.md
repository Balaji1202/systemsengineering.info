Each request takes about 250 µs end to end: 31 µs in the handler and about 219 µs everywhere else.

- **Handler 3 times faster:** 31 → about 10 µs. New total about 229 µs. Throughput with 8 workers: `8 / 229 µs` ≈ 34,900 requests per second, about **+9%**.
- **Server overhead cut by a third:** 219 → 146 µs. New total about 177 µs. Throughput: `8 / 177 µs` ≈ 45,200 requests per second, about **+40%**.

The bigger share wins, even with a smaller relative improvement. Amdahl's law in one line: a fix can never save more than the share of time it touches.

Before deciding at all, measure two things:

1. **Whether anyone needs more.** At 31,700 requests per second per instance and a p99 of 0.4 ms, the service may already be far past its target. Then neither change is worth the risk.
2. **Where the 219 µs actually go.** The estimate assumes the non-handler time is the server. Part of it is the load generator itself, which runs on the same machine. Profile the service under load (or run the load generator on another machine) before assuming a new server would help. The profile decides, not the estimate.
