**Prediction and typical outcome.** With normal deletions and the setup from [Probes and zero-downtime rollouts](info:probes-rollouts) (readiness, a drain or `preStop` pause, exec-form entrypoint), expect zero or close to zero failed requests. With forced deletions, expect a handful of failures around each deletion.

**Why.** A normal deletion follows the graceful path: the pod is removed from the EndpointSlice, the `preStop` pause gives proxies time to stop routing to it, then `SIGTERM` lets the JVM finish in-flight requests before it exits. A forced deletion with a zero grace period skips all of that: the container is killed immediately, so requests in flight on it fail, and for a moment proxies may still route new connections to an address that no longer answers.

**What each simulates.**

- Graceful deletions simulate the platform's routine disruptions: rolling updates, scale-downs, node drains for upgrades. These should never cost requests, and the drill proves whether they don't.
- Forced deletions simulate crashes: a node losing power, a kernel panic, the OOM killer. Some requests will fail. What matters then is that clients retry safely (idempotent requests, retries with backoff and a budget; see [Reliability patterns](info:reliability-patterns)) and that capacity recovers quickly.

If the graceful run shows failures, the usual suspects are a missing `preStop` or drain pause, a shell-form `ENTRYPOINT` that never passes `SIGTERM` to the JVM, or a request loop going through `kubectl port-forward` instead of the Service.
