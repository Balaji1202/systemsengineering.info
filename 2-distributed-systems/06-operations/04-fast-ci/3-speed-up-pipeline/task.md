importance: 4

---

# Speed up this pipeline

A team's pipeline runs as one job with these steps, in this order. The times are from the job's log:

| Step | Time |
|---|---|
| Download dependencies (no cache) | 3 min |
| Build the Docker image | 4 min |
| Integration tests (Testcontainers) | 6 min |
| Unit tests | 2 min |
| Format check | 0.5 min |
| Push the image (on every branch) | 1 min |

The total is 16.5 minutes, and a formatting mistake is reported after 16 minutes. Redesign the pipeline. Give the new order and structure, estimate the time to the first failure for a formatting mistake, and the total time for a green run. State any assumptions.
