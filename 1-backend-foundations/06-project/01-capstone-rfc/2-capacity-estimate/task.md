importance: 4

---

# Your own capacity estimate

Suppose the scheduler must accept 5,000 jobs per second at peak, the average stored row (with indexes) is 500 bytes, peak lasts 4 hours a day, and the rest of the day averages 500 jobs per second.

1. How many rows and how many gigabytes are written per day?
2. With 7-day retention, how big does the `jobs` table get?
3. One job is 3 Postgres statements (insert, claim, complete). How many statements per second at peak?

Show the arithmetic.
