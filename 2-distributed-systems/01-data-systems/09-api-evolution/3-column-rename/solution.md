During the rolling deploy, some instances run the old code. The moment the migration runs, old instances' queries that mention `phone` fail ("column does not exist") until they're replaced. If the migration runs after the deploy instead, new instances fail until it does. Either way there's a window of errors, and rolling back the code doesn't roll back the rename.

A safe sequence:

1. **Migration:** `ALTER TABLE customers ADD COLUMN phone_e164 text;` (adding a nullable column is quick and doesn't break old code).
2. **Deploy:** new code writes both columns and reads `phone_e164`, falling back to `phone` when it's null.
3. **Backfill:** `UPDATE customers SET phone_e164 = phone WHERE phone_e164 IS NULL`, in batches (say 10,000 rows per transaction) so it doesn't lock the table or bloat it in one go.
4. **Deploy:** code reads and writes only `phone_e164`.
5. **Migration, later:** `ALTER TABLE customers DROP COLUMN phone;` once no running code (including the version you might roll back to) uses it.

Each step is compatible with the code running before and after it.
