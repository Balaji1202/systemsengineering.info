In `Api.main`, next to the queue gauges:

```java
METRICS.gauge("db_pool_active", () -> pool.getHikariPoolMXBean().getActiveConnections());
METRICS.gauge("db_pool_waiting", () -> pool.getHikariPoolMXBean().getThreadsAwaitingConnection());
```

Scraped three seconds into a 3,000-per-second test against a pool of 2:

```
# TYPE db_pool_active gauge
db_pool_active 2.0
# TYPE db_pool_waiting gauge
db_pool_waiting 157.0
```

Both connections busy and 157 requests waiting in line: the pool is the bottleneck, read straight off a dashboard instead of inferred from latency. `db_pool_waiting` above zero for more than a moment is worth a warning; growing steadily, it's the same story as `jobs_ready`, a queue whose arrivals outpace its service.

Note that the gauges cost almost nothing: they read counters HikariCP keeps anyway, unlike the database-backed queue gauges.
