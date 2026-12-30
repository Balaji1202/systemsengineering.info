importance: 4

---

# Find the cardinality bomb

A teammate adds this to `wrap` to "see which jobs are slow":

```java
METRICS.observe("http_request_duration_seconds",
        "path=\"" + ex.getRequestURI().getPath() + "\",client=\""
        + ex.getRequestHeaders().getFirst("User-Agent") + "\"", nanos / 1e9);
```

1. How many time series does this create after a day of normal traffic, with 2 million `GET /jobs/{id}` calls from about 50 different client versions? Each histogram series is 14 lines (11 buckets, `+Inf`, sum, count).
2. Name two more problems with the `client` label besides its size.
3. How would you answer "which jobs are slow?" instead?
