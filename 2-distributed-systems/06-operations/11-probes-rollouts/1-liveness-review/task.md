importance: 5

---

# Review these probes

A teammate wrote this for the payments service, which needs Postgres to do anything useful and calls a fraud-scoring service for some payments (when fraud scoring is down, payments under 50 euros are accepted without a score):

```yaml
livenessProbe:
  httpGet: { path: /health, port: 8080 }   # checks Postgres and the fraud service
  periodSeconds: 5
  failureThreshold: 1
readinessProbe:
  httpGet: { path: /health, port: 8080 }
  periodSeconds: 5
  failureThreshold: 1
```

The JVM takes about 40 seconds to start. List what will go wrong, including during a 2-minute Postgres failover and during a fraud-service outage, and write better probes and endpoints.
