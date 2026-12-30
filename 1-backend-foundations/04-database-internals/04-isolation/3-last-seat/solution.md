**Overbooking is write skew.** Five requests each counted 29 bookings, each decided there was room, and each inserted a *different* row. No row was written twice, so even Repeatable Read wouldn't object. Fixes, from simplest:

- Keep a seat counter on the workshop and let a constraint guard it:

  ```sql
  ALTER TABLE workshops ADD COLUMN seats_left int NOT NULL CHECK (seats_left >= 0);

  BEGIN;
  UPDATE workshops SET seats_left = seats_left - 1 WHERE id = 7;   -- fails with 23514 when full
  INSERT INTO bookings (workshop_id, user_id) VALUES (7, 1234);
  COMMIT;
  ```

  The `UPDATE` locks the workshop row, so concurrent bookings queue, and the `CHECK` rejects the 31st. This is the same pattern [the ledger](info:ledger) uses for balances.

- Or lock the workshop row before counting: `SELECT ... FROM workshops WHERE id = 7 FOR UPDATE;` then count and insert. Every booking for workshop 7 now runs one at a time.
- Or run the original transaction at `SERIALIZABLE` with a retry loop. Postgres detects the read/write dependency on `bookings` and aborts all but one of the racing transactions.

**The double booking is check-then-act on uniqueness.** Two requests from the same user (a double click) both passed. Only a constraint makes this impossible:

```sql
ALTER TABLE bookings ADD CONSTRAINT bookings_once UNIQUE (workshop_id, user_id);

INSERT INTO bookings (workshop_id, user_id) VALUES (7, 1234)
ON CONFLICT (workshop_id, user_id) DO NOTHING;
```

With `ON CONFLICT DO NOTHING`, the second request inserts nothing and the application can report "already booked". When the counter approach is used too, decrement `seats_left` only if the insert actually inserted a row (check the update count, or insert first), otherwise a duplicate request would use up a seat.
