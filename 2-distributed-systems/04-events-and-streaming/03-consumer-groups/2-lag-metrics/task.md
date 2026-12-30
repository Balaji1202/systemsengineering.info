importance: 4

---

# Expose lag as a metric

Write `LagExporter.java`: given a group id, it serves `http://127.0.0.1:9400/metrics` in the Prometheus text format, with one line per partition:

```
kafka_consumer_lag{group="click-counter",topic="clicks-...",partition="0"} 289
```

Compute the lag on each request with `Admin`. Use the JDK's `com.sun.net.httpserver.HttpServer`.

Then write, in words and in PromQL, the alert rules for a falling-behind group and for a stuck partition.
