What goes wrong:

1. **Startup.** Liveness starts checking right away and allows a single failure. A JVM that needs 40 seconds is killed after about 5 seconds, every time: the pod never starts and ends in `CrashLoopBackOff`.
2. **Postgres failover.** `/health` fails on every pod at once, and liveness restarts all of them. When Postgres comes back, every pod is in the middle of a 40-second startup, so the outage lasts longer than the failover, and all pods reconnect at the same moment.
3. **Fraud-service outage.** The fraud service isn't required (small payments work without it), yet `/health` fails, so every pod is restarted, and removed from traffic. A partial degradation becomes a full outage of payments.
4. **`failureThreshold: 1`** on both means one slow response (a garbage-collection pause, a burst of load) restarts or removes a healthy pod.

A better setup:

- `/healthz`: returns 200 if the process can answer HTTP. No dependency checks.
- `/readyz`: returns 200 if Postgres answers a quick query (with a short timeout, say 1 second) and the pod isn't draining. It does **not** check the fraud service; the code handles that outage itself with its fallback rule.

```yaml
startupProbe:
  httpGet: { path: /healthz, port: 8080 }
  periodSeconds: 5
  failureThreshold: 24        # up to 120 s to start, three times the normal startup
readinessProbe:
  httpGet: { path: /readyz, port: 8080 }
  periodSeconds: 5
  failureThreshold: 2
livenessProbe:
  httpGet: { path: /healthz, port: 8080 }
  periodSeconds: 10
  failureThreshold: 3
```

During the Postgres failover, all pods become not ready, so the Service has no endpoints and callers get fast connection errors instead of slow timeouts; the pods stay up with warm JVMs and return within 10 seconds of Postgres. During a fraud-service outage, nothing changes at the platform level, which is right: the application degrades as designed.
