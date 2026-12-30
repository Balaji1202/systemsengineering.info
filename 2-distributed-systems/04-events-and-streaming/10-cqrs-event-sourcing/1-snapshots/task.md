importance: 4

---

# Add snapshots

Give `account-9` 10,050 events (generate them with one `INSERT ... SELECT ... FROM generate_series`). Add a `snapshots (stream_id, version, balance)` table and store a snapshot every 100 events.

Load the account two ways, by replaying all events and by starting from the latest snapshot and replaying only the events after it. Check both give the same state, and time each (best of 20 runs).

What new problem do snapshots bring when an event's meaning or `apply` logic changes?
