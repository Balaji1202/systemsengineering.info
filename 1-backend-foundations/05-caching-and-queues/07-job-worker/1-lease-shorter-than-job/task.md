importance: 4

---

# A lease shorter than the job

The worker uses a 2-second lease. Suppose a job sometimes takes 5 seconds (a slow downstream API). Walk through what happens with two workers, step by step. Which guarantees still hold, and which are lost? How would you fix it without making every lease huge?
