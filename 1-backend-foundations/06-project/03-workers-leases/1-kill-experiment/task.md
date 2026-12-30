importance: 5

---

# Run the kill experiment

Reproduce experiment 1 yourself:

1. Submit 12 `sleep` jobs of 3,000 ms.
2. Start worker A with `SLOTS=4 LEASE_SECONDS=2`, and `kill -9` it while it holds jobs.
3. Start worker B with the same settings and wait until all jobs succeed.

Then answer from the database, with SQL: how many jobs needed two attempts, how many executions started in total, and which worker started each? Explain why "executions" and "completions" differ.
