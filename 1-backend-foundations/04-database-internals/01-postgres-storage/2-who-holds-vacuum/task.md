importance: 5

---

# Who is holding back VACUUM?

A table's size keeps growing although its row count is flat, and `VACUUM (VERBOSE)` reports thousands of rows that "are dead but not yet removable".

Write a query against `pg_stat_activity` that lists the sessions most likely to be responsible, oldest first, with how long their transaction has been open and what they last ran. Test it: open a transaction in one psql session, leave it idle, and run your query from another.

Then name two settings or practices that would stop this from happening again.
