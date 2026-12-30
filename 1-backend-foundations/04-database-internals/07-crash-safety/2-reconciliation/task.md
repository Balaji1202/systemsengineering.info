importance: 4

---

# A reconciliation job

Invariant checks after a test are good; in production you want them running every night. Write the SQL for a reconciliation job over the ledger that reports:

1. every transfer that doesn't have exactly two entries summing to zero, with the credit equal to the transfer's amount;
2. every account whose balance doesn't equal its starting balance (100000) plus its entries;
3. the sum of all entries in the ledger.

Test it on a healthy ledger (after the safe test) and on a broken one (after running the version without `setAutoCommit(false)` from the previous article's task).
