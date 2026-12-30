importance: 4

---

# A recording that is already running

Incidents rarely wait for you to attach a profiler. Configure the `Search` service so that a low-overhead recording runs from startup and keeps the last 30 minutes, capped at 250 MB.

Put it under load, then, without restarting it, write the recording to a file and check whether it identifies the same hot line as the article's `settings=profile` recording. How do the two differ?
