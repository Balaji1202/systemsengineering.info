importance: 4

---

# Reconcile a settlement file

The provider's daily settlement file is loaded into this table:

```sql
CREATE TABLE settlement_lines (
    provider_ref  text NOT NULL,
    our_reference uuid,                -- the payment id we sent as the reference
    kind          text NOT NULL,       -- 'charge', 'refund', 'fee'
    amount_minor  bigint NOT NULL,
    currency      char(3) NOT NULL
);
```

Using the `payments` table from the article, write one SQL query that lists every charge where the provider and we disagree: charges we have no record of, payments we think are captured but the provider didn't settle, payments the provider settled while we think they're pending or failed, and amount differences. For each, say what the likely cause is.
