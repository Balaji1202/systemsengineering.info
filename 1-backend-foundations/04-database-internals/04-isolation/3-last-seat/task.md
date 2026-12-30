importance: 3

---

# The last seat

A workshop has 30 seats. The booking service does this, at the default isolation level:

```sql
BEGIN;
SELECT count(*) FROM bookings WHERE workshop_id = 7;      -- 29
-- the application checks: 29 < 30, so there's room
INSERT INTO bookings (workshop_id, user_id) VALUES (7, 1234);
COMMIT;
```

On launch day the workshop ends up with 34 bookings, and one user is booked twice. Name the anomaly behind each problem, and fix both. You may change the schema.
