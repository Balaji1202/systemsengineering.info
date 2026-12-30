The program dies with an exception:

```
Exception in thread "main" java.util.concurrent.ExecutionException: org.postgresql.util.PSQLException: Cannot rollback when autoCommit is enabled.
```

The PostgreSQL driver refuses `commit()` and `rollback()` on an autocommit connection, so the first duplicate or insufficient-funds request blows up. That's loud, which is good. But by the time it fails, the damage is done, because in autocommit mode **every statement had already committed on its own**. Check the database:

```sql
SELECT sum(balance), count(*) FILTER (WHERE balance < 0) FROM accounts;
SELECT count(*) AS transfers, (SELECT count(*) FROM entries) AS entries FROM transfers;
SELECT count(*) FROM transfers t
WHERE (SELECT count(*) FROM entries e WHERE e.transfer_id = t.id) <> 2;
```

A typical run:

```
   sum   | count
---------+-------
 1866845 |     0

 transfers | entries
-----------+---------
       500 |     947

 count
-------
    39
```

39 transfers don't have exactly two entries.

- **Money was created.** When the account receiving money has the lower id, its credit runs first and commits immediately. Then the debit fails the `CHECK`, and the "rollback" can't undo the credit, which is already committed.
- **Transfers without their entries.** The same failure leaves a transfer row with one entry, or none.
- **Rejected transfers still hold their idempotency keys.** The transfer row committed before the failure, so a retry of a rejected transfer would now be reported as a duplicate and never applied.
- **The per-account check still passes** (each committed credit wrote its entry), which shows why you need several invariants: each catches different damage.

One missing line turns a correct design into the naive one, and the code still looks right on review. That's why the transaction boundary deserves its own test, and why frameworks make it declarative (`@Transactional` in Spring, see [Transactions](https://balaji1202.github.io/java.info/transactions.html)).
