importance: 4

---

# Scale the workers

The orders workers process jobs from a Postgres-backed queue. Each worker handles about 20 jobs per second, mostly waiting on a payment API, at about 15 percent CPU. Each worker holds 5 database connections; the database allows 150 connections in total, and the API pods already use 60. Normal load is 100 jobs per second, with daily peaks of 600.

1. Explain what a CPU-based HPA with a 60 percent target would do during a peak.
2. Design the scaling: the signal, the target, `minReplicas` and `maxReplicas`, with the arithmetic behind each.
3. What happens if a peak of 2,000 jobs per second arrives?
