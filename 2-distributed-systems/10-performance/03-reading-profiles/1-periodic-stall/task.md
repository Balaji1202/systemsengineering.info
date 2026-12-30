importance: 5

---

# Remove the stall

Run `StallServer` from the article under load and confirm the long waits with `jfr view contention-by-site`.

Then change the refresh job so request threads never wait for it: it may still take 500 ms to build the new table. Measure the maximum latency again with the same load, and check that the contention view is empty.
