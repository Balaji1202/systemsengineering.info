1. **`preStop` sleep: 5 seconds**, comfortably above the 3-second propagation time. **Grace period: 50 seconds**: 5 seconds of preStop, plus the 40-second export, plus a few seconds of margin. Timeline: at 0 s the pod is deleted and endpoint removal starts; until 5 s the pod still serves anything that arrives; at 5 s `SIGTERM` arrives, the app stops accepting and waits for in-flight requests; by 45 s even an export that arrived at 5 s is done; at 50 s anything left gets `SIGKILL`.
2. It's started at −1 s, so it needs until 39 s. The preStop runs until 5 s, the drain waits, and at 30 s, the default grace period, the JVM gets `SIGKILL`. The export is cut off 9 seconds before it would have finished; the client sees a broken connection.
3. Options:
   - **Make long work asynchronous.** `POST /exports` creates a job and returns `202 Accepted` with a job ID; a worker produces the CSV and the client downloads it later. Web pods then only serve short requests, and the job can be retried if a worker dies.
   - **Make it resumable or retryable.** If clients retry failed exports automatically (and the export is idempotent), a cut-off export costs time but not correctness.
   - Route exports to a separate Deployment with a long grace period and infrequent deploys, so the main service keeps fast rollouts.

A long grace period has a cost of its own: every rollout and node drain waits for it, pod by pod.
