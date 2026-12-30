1. **Unsafe, mildly.** Two comments a few milliseconds apart on different servers can swap order. For comments that's usually acceptable; if order matters (a reply must follow its question), use a database sequence or have the database set `created_at` from a single clock.
2. **Safe.** Display, and a few seconds of error don't matter.
3. **Unsafe.** The worker's clock and the database's clock may differ, and the worker may pause between the check and the write. Measure the lease on the worker's monotonic clock with a safety margin, and, more importantly, protect the write with a **fencing token** (see [process pauses and fencing](info:process-pauses-fencing)).
4. **Unsafe.** A clock adjustment during the call produces a wrong or negative duration. Use `System.nanoTime()`.
5. **Safe.** An error of seconds or even minutes on a 30-day threshold changes nothing.
