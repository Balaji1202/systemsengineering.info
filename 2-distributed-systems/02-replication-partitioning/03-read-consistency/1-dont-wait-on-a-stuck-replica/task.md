importance: 5

---

# Don't wait on a stuck replica

With replay paused, every post-write read in `ProfileService` waited 50 ms before falling back to the primary.

Change the service so that a background task checks the replica's lag once a second, and while the replica is more than 5 MB of WAL behind the primary (or unreachable), reads skip it entirely and go to the primary without waiting. Rerun `ProfileCheck` with replay paused, and with it resumed.
