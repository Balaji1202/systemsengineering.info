importance: 4

---

# Remove SKIP LOCKED

Write `JobQueue.java`: create a `jobs` table with 20 `ready` rows, then run four workers on virtual threads. Each worker, in a transaction, claims a job with the article's `FOR UPDATE SKIP LOCKED` query, sleeps 20 ms to "process" it while holding the lock, marks it `done`, and commits, until no ready jobs are left. Print which jobs each worker processed and the total time.

Then remove `SKIP LOCKED`, leaving `FOR UPDATE`. Before running it, predict: will two workers process the same job? Will any job be skipped? Will it be faster or slower?

Run both versions a few times, compare the output and time, and explain what happens.
