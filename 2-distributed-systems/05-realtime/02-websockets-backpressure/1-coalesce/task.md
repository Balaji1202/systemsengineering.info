importance: 4

---

# Keep only the latest

A dashboard shows the progress of many runs over one WebSocket. Each progress message replaces the previous one for the same run, so a slow client only needs the **newest** message per run.

Write a send queue, `LatestQueue`, with `offer(String key, byte[] frame)` and `take()`, that never holds more than one message per key. Show that after 500 progress updates for each of two runs, with nothing taken, it holds two messages, and they're the latest ones.

Why is this better than drop-oldest for this data, and why would it be wrong for chat messages?
