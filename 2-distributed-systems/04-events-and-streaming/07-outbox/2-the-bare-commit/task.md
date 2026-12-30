importance: 4

---

# Reintroduce the bug

Run the stress test with `buggy` as its argument, which replaces the per-record commit with a bare `consumer.commitSync()`. Compare the output with a normal run.

Then explain: why doesn't any single-crash test with a handful of orders catch this, and what would you put in a code review checklist to catch it?
