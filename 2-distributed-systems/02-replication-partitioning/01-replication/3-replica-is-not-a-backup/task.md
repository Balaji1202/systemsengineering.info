importance: 3

---

# A replica is not a backup

On `pg-primary`, create a table with a few rows, check that the replica has them, then run `DROP TABLE` on the primary. How long does the replica keep the table?

Then answer: what would you need to get the table back, and why doesn't replication provide it?
