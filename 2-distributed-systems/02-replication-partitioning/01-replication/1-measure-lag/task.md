importance: 4

---

# Watch the lag

With `pg-primary` and `pg-replica` running, insert two million rows on the primary in one statement, and while it runs, sample the replica's lag (in bytes and in time) about ten times a second.

How far behind does the replica get? How long after the insert finishes does it catch up? What would a user reading from the replica see during that time?
