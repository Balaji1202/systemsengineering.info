The drill's `main` already reads the option:

```java
int poolSize = opts.contains("pool100") ? 100 : 8;     // 8 is the default
```

A typical run, next to the earlier ones:

```
hang local coalesce:          errors   7.6%  p50    0 ms  p99  6253 ms  DB queries/s   86
hang local coalesce breaker:  errors   0.0%  p50    0 ms  p99   131 ms  DB queries/s   82
hang local coalesce pool100:  errors   0.0%  p50    0 ms  p99   173 ms  DB queries/s   80
```

With 100 connections, up to 100 calls can wait on the hung Redis at the same time, about 2,000 calls per second at 50 ms each, far more than the 400 per second arriving. The pool queue never forms, so the p99 is back to normal: each unlucky request pays its 50 ms timeout and moves on.

It doesn't make the breaker unnecessary:

- **Every miss still pays the full timeout.** The p99 includes 50 ms of waiting for nothing, at least once and often twice per miss. The breaker pays it five times, then skips Redis entirely.
- **The headroom is specific to this load.** At 2,500 requests per second, or with a 500 ms timeout, 100 connections are exhausted just the same. A breaker's protection doesn't depend on the arithmetic.
- **Connections aren't free.** Each instance holds up to 100 sockets to Redis; with 50 instances that's 5,000 connections, each using memory on the Redis server. When Redis comes back, all those connections reconnecting at once are a load spike of their own.

Size the pool for normal load with some headroom, set a maximum wait, and use the breaker for failures.
