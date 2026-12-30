importance: 4

---

# A job that kills its worker

Some jobs don't fail politely: they make the worker run out of memory, or crash the JVM, every single time. Such a job never reaches `fail()`, so `attempts >= max_attempts` is never checked.

1. Trace what happens to such a job with the current `claim()` query, over many worker restarts.
2. Change the design so that a job whose lease expired with no attempts left becomes `dead` instead of being claimed again. Write the SQL.
