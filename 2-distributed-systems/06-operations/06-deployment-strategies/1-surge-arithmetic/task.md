importance: 4

---

# Six replicas, surge 2, unavailable 1

A Deployment has 6 replicas, `maxSurge: 2` and `maxUnavailable: 1`.

1. Before running anything, work out the most pods that can exist at once and the fewest ready pods during the rollout.
2. Run the article's `RollingUpdate.java` with these numbers and check your answer.
3. The service needs 5 ready pods to handle peak traffic. Is this rollout safe at peak? What would you change?
