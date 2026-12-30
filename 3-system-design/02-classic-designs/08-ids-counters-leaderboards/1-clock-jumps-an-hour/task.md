importance: 4

---

# The clock jumps back an hour

A bad NTP configuration steps one server's clock back by a full hour. The guarded `Snowflake` generator from the article keeps running on that server.

1. What does `nextId()` do for the next hour? Are the IDs still unique? Still time-ordered with other nodes' IDs?
2. The process restarts in the middle of that hour. What happens now?
3. Change the policy. What should the generator do for small steps and for large ones?
