importance: 3

---

# Design InstallSnapshot

A follower is at index 3,000. The leader has taken a snapshot at index 5,000 and deleted its log up to there. Design the `InstallSnapshot` message and what the follower does with it:

1. Which fields does the message need?
2. What does the follower do with its own log, in the two cases where its log does and doesn't contain an entry at the snapshot's last index with the same term?
3. What must the follower persist, and in which order, so that a crash halfway leaves it in a valid state?
4. A snapshot can be gigabytes. How would you send it?
