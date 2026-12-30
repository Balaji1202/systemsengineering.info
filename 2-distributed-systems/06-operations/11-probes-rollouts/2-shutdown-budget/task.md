importance: 4

---

# Size the grace period

The orders service has these properties:

- Endpoint changes take up to 3 seconds to reach every proxy and the ingress controller.
- The p99.9 request duration is 2 seconds, and the longest request type (a CSV export) can take 40 seconds.
- The pod runs a `preStop` sleep, and the application drains in-flight requests on `SIGTERM`.

1. Choose the `preStop` sleep and `terminationGracePeriodSeconds`, and explain the timeline.
2. What happens to a CSV export that started 1 second before the pod was deleted, with the default grace period of 30 seconds?
3. Give two ways to deal with the exports other than raising the grace period further.
