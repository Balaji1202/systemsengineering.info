importance: 5

---

# Percentiles from a log

An access log has one request per line, with the latency in milliseconds as the last field:

```
2026-12-01T10:00:00.120Z GET /orders/7 200 43
2026-12-01T10:00:00.131Z GET /orders/9 200 51
2026-12-01T10:00:00.140Z GET /orders/3 500 1204
```

Write `LatencyReport.java` that reads such a file and prints the count, the mean, and p50, p95, p99 and max. Generate a test file with 10,000 lines where 98% of latencies are between 20 and 80 ms and 2% are between 500 and 2,000 ms.

How does the mean compare with p50 and p99? Which of these numbers would you put on a dashboard?
