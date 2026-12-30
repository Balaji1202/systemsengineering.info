`ready()` calls `pool.getConnection()`, which waits up to `POOL_TIMEOUT_MS` (5 seconds) for a free connection. The probe gives up after 1 second, so it counts as a failure. After a few failures the instance is marked not ready and taken out of the load balancer.

That's partly right: an instance whose pool is saturated really can't take more work. But if *every* instance is saturated, they all go unready at once, and the service has no instances serving at all, which is worse than serving slowly.

Options, depending on what you want readiness to mean:

- Keep the check cheap and bounded: test the database with a short timeout of its own rather than waiting in the general pool queue (a separate tiny pool, or `HikariPoolMXBean` statistics instead of a real connection).
- Decide explicitly whether "overloaded" should mean "not ready". Many teams say no: readiness answers "can I work at all?", and overload is handled by [rate limiting](info:rate-limiting) and autoscaling instead.

Either way, the lesson is that health checks share resources with real traffic, and they can fail for reasons you didn't plan for.
