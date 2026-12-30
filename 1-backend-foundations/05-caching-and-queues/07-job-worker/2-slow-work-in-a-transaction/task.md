importance: 3

---

# Why not one big transaction?

A teammate suggests a simpler worker: open a transaction, `SELECT ... FOR UPDATE SKIP LOCKED` one ready job, do the work, mark it done, commit. No lease column is needed: if the worker dies, the transaction rolls back, the lock is released, and the job is ready again.

That's true. What does it cost when jobs take 30 seconds each and 50 workers run at once?
