A `FULL JOIN` keeps rows that exist on only one side, which are exactly the interesting ones:

```sql
SELECT coalesce(p.id, s.our_reference) AS payment,
       p.status,
       p.amount_minor AS ours,
       s.amount_minor AS provider,
       CASE
           WHEN p.id IS NULL                     THEN 'charge we have no record of'
           WHEN s.provider_ref IS NULL           THEN 'captured here, not settled'
           WHEN p.status <> 'captured'           THEN 'settled, but our status is ' || p.status
           WHEN p.amount_minor <> s.amount_minor THEN 'amount differs'
       END AS problem
FROM (SELECT * FROM payments WHERE status IN ('captured', 'pending_confirmation', 'failed')) p
FULL JOIN (SELECT * FROM settlement_lines WHERE kind = 'charge') s ON s.our_reference = p.id
WHERE p.id IS NULL
   OR (s.provider_ref IS NULL AND p.status = 'captured')
   OR (s.provider_ref IS NOT NULL AND p.status <> 'captured')
   OR p.amount_minor <> s.amount_minor
ORDER BY payment;
```

On a small test dataset with one problem of each kind (plus one payment that matched and doesn't appear):

```
               payment                |        status        | ours | provider |                     problem
--------------------------------------+----------------------+------+----------+-------------------------------------------------
 11111111-1111-1111-1111-111111111111 | captured             | 5000 |     4500 | amount differs
 22222222-2222-2222-2222-222222222222 | pending_confirmation | 7000 |     7000 | settled, but our status is pending_confirmation
 33333333-3333-3333-3333-333333333333 | failed               | 1500 |     1500 | settled, but our status is failed
 99999999-9999-9999-9999-999999999999 |                      |      |      800 | charge we have no record of
```

Likely causes:

- **Amount differs:** a partial capture we didn't model, a currency conversion, or a bug that sent the wrong amount. Investigate by hand.
- **Settled but pending:** the reconciler isn't running or is stuck. Every row here is a customer waiting for an order.
- **Settled but failed:** the dangerous one. Somebody treated a timeout as a failure; the customer was charged and told it failed. Capture it (or refund it) and find the code path.
- **No record at all:** a crash between the provider call and our insert, or a payment row deleted. With the design in the article this shouldn't happen, because the row is created *before* the provider call; if it does, it's a bug.
- **Captured here, not settled** (none in the sample): normal for a day or two of settlement delay; alert only when it's older than the provider's settlement window.

Run this daily, store each result, and treat a non-empty result as a ticket, not a log line. Refunds and fees get the same treatment with their own `kind`.
