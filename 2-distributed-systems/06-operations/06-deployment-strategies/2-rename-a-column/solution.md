**Release 1: expand.**

```sql
ALTER TABLE orders ADD COLUMN amount_cents bigint;   -- nullable, no default: a quick metadata change
```

Code reads and writes `amount` only, as before. Run the migration before deploying anything else. Rollback: trivial, the old code ignores the new column.

**Release 2: write both, read new with a fallback.**

Code writes `amount` and `amount_cents` on every insert and update, and reads `amount_cents`, falling back to `amount * 100` when it's null. During the rolling update, old pods write only `amount`; the fallback covers those rows. Rollback: to release 1 is safe, because `amount` is still written by everyone.

**Backfill**, as a job, not a migration that runs at startup:

```sql
UPDATE orders SET amount_cents = round(amount * 100)
WHERE id IN (SELECT id FROM orders WHERE amount_cents IS NULL LIMIT 5000);
```

Repeat until no rows are updated, with a short pause between batches, watching database load and replica lag. 80 million rows in 5,000-row batches is 16,000 small transactions instead of one huge one that locks rows for a long time and bloats the table.

Verify before moving on:

```sql
SELECT count(*) FROM orders WHERE amount_cents IS NULL;                         -- 0
SELECT count(*) FROM orders WHERE amount_cents <> round(amount * 100);          -- 0
```

**Release 3: read new only.** Code reads only `amount_cents`, and still writes both (so release 2 remains a safe rollback target). Watch it in production for a while.

**Release 4: stop writing the old column.** Code writes only `amount_cents`. From here, rolling back to release 2 or 3 would read stale `amount` values for new rows, so wait until you're confident in release 3 first. Optionally add `ALTER TABLE orders ALTER COLUMN amount_cents SET NOT NULL` (it scans the table to check; on a large table, add a `CHECK (amount_cents IS NOT NULL) NOT VALID` constraint and validate it separately).

**Release 5: contract.** `ALTER TABLE orders DROP COLUMN amount;`, in a later release, after nothing has referenced it for a while (check reports, analytics jobs and other services too).

Five releases for one rename looks slow. Each one is small, independently reversible, and never breaks the version running next to it.
