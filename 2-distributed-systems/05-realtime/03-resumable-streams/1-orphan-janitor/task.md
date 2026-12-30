importance: 5

---

# Clean up orphaned runs

After a crash, runs stay `running` forever and their streams never end. Write one SQL statement, a **janitor** to run every minute, that:

- finds runs in `running` with no new event for 30 seconds,
- marks them `failed`,
- appends a final `done` event with `{"status":"failed","reason":"no progress for 30 s"}`, with the right sequence number,

all atomically, so it can't race with a worker that is still alive and appending, or with a cancel. Test it: start a run, kill the server, wait 30 seconds, run the janitor twice.

Why is "no event for 30 seconds" a weaker signal than an expired lease?
