importance: 4

---

# Read your writes from a follower

Follower reads are cheap but stale. Give a client **read your writes** on followers: after a write is acknowledged, the client remembers a position in the log that covers its write, and a follower serves its read only once it has applied at least that far.

Use the leader's `lastApplied` at the moment of the acknowledgement as the token. Repeat the stale-read experiment (200 writes, a read on each follower) with the wait, and measure how stale reads are and how long the waits are.
