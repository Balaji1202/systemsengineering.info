```sql
-- Transfers whose entries don't form one debit and one matching credit.
SELECT t.id, t.amount, count(e.id) AS entries, coalesce(sum(e.amount), 0) AS entries_sum
FROM transfers t
LEFT JOIN entries e ON e.transfer_id = t.id
GROUP BY t.id, t.amount
HAVING count(e.id) <> 2
    OR sum(e.amount) <> 0
    OR sum(e.amount) FILTER (WHERE e.amount > 0) <> t.amount
ORDER BY t.id
LIMIT 5;

-- Accounts whose balance doesn't match their entries.
SELECT a.id, a.balance, 100000 + coalesce(sum(e.amount), 0) AS from_entries
FROM accounts a
LEFT JOIN entries e ON e.account_id = a.id
GROUP BY a.id, a.balance
HAVING a.balance <> 100000 + coalesce(sum(e.amount), 0);

-- The books as a whole: every transfer sums to zero, so all entries must too.
SELECT sum(amount) AS all_entries FROM entries;
```

The `LEFT JOIN` matters: a transfer with *no* entries would vanish from an inner join, and that's exactly the kind of damage you're looking for.

On a healthy ledger, the first two queries return no rows and `all_entries` is `0`.

On the ledger broken by the missing `setAutoCommit(false)`:

```
 id  | amount | entries | entries_sum
-----+--------+---------+-------------
  50 |  33634 |       1 |       33634
  60 |  27273 |       0 |           0
 111 |  49906 |       1 |       49906
 121 |  45451 |       1 |       45451
 145 |  40798 |       1 |       40798

 id | balance | from_entries
----+---------+--------------
(0 rows)

 all_entries
-------------
      497692
```

Transfers with a lone credit (money created) or no entries at all, and entries that sum to 4,976.92 instead of zero. The per-account query finds nothing, because each committed credit also committed its entry. Only the transfer-level and whole-ledger checks catch this failure, which is why a reconciliation job checks the books from several angles.

In production, run it against a replica or at a quiet hour (the queries read every entry), store the result, and alert on any non-empty output. For a big ledger, reconcile incrementally: only transfers since the last run, plus a running total.
