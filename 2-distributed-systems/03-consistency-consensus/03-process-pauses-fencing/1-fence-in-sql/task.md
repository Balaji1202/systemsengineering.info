importance: 5

---

# Fence a write in SQL

A `reports` table holds one row per report. Workers that hold a lease write the report body. Add a column for the fencing token and write the `UPDATE` each worker runs, so that this sequence leaves B's version in place:

1. B (token 34) writes `v2 from B`.
2. A (token 33), waking from a pause, writes `v1 from A`.

Run it in PostgreSQL 18 and show the final row. How does the worker know its write was rejected?
