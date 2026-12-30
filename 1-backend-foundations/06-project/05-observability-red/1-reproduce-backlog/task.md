importance: 5

---

# Reproduce the backlog

Start the API and one worker with `SLOTS=2`. Submit about 8 jobs per second of `{"kind":"sleep","payload":{"ms":1000}}` for 30 seconds, and print `jobs_ready` and `jobs_oldest_ready_age_seconds` from `/metrics` every 3 seconds. Halfway through, start a second worker with `SLOTS=8` and a different `METRICS_PORT`.

Before you run it, predict how fast `jobs_ready` grows in the first phase and what happens in the second. Then compare with what you see.
