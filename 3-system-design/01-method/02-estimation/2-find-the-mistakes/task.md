importance: 4

---

# Find the mistakes

A colleague's estimate for a messaging feature:

> 10 million daily users send 20 messages each: 200 million messages a day, which is 2,315 messages per second, so we need capacity for 2,315 writes per second. Each message is 1 KB, so storage is 200 GB per year. Our network link is 1 Gb, so bandwidth of 2,315 KB/s is fine. One Postgres server can do 10,000 writes per second, so we need one server.

Find every mistake.
