importance: 4

---

# A log shipper that never blocks

Write `NonBlockingShipper.java`: a logging front end for an application, plus a background thread that ships batches.

- `log(level, message)` runs on the application's request path. It must never wait, no matter what the backend does.
- Redact `password=`, `token=` and `api_key=` values before a line is buffered.
- Use a bounded buffer of 10,000 lines. When it's more than half full, drop `debug` lines first; when it's full, drop anything, and count what was dropped by level.

Simulate 6 seconds at about 40,000 lines per second (10% `info`, 90% `debug`), with the backend down during seconds 2 and 3. Print per second what was buffered, shipped and dropped, and the slowest `log()` call.
