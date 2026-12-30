importance: 4

---

# Drop a month

Make a copy of `ev_r` with the same four monthly partitions. Remove January's data from the original with `DELETE`, and from the copy with `DETACH PARTITION` followed by `DROP TABLE`. Time both. Then explain why the difference grows with table size, and what the `DELETE` leaves behind.
