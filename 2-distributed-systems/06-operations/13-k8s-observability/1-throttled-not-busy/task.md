importance: 5

---

# Throttled, not busy

The orders service runs 4 pods, each with `requests.cpu: 500m` and `limits.cpu: 1`. Since a release that added a JSON export endpoint, p99 latency on all routes went from 120 ms to 450 ms. The dashboard shows:

- average CPU usage per pod: 0.45 cores (45% of the limit)
- CPU throttling ratio per pod: 0.38
- working set: 60% of the memory limit, flat
- no restarts, all pods ready, error ratio unchanged

A teammate says: "CPU is at 45%, so it can't be CPU. Must be the database." What do you say, what would you check to confirm, and what are two possible fixes?
